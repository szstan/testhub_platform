import time
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock

import pytest
from django.core.cache import cache
from django.db import connection
from django.db.models.query import QuerySet
from django.test import RequestFactory, override_settings
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken

from apps.users.models import User
from apps.projects.models import Project, ProjectMember, ProjectEnvironment
from apps.versions.models import Version

@pytest.fixture(autouse=True)
def clean_cache():
    cache.clear()
    yield
    cache.clear()

@pytest.fixture
def actor(db):
    return User.objects.create_user(username='foundation-owner',password='Current-pass-1')

@pytest.fixture
def client(actor):
    api=APIClient();api.force_authenticate(actor)
    return api

@pytest.mark.django_db
def test_profile_patch_persists_only_self_fields(actor,client):
    other=User.objects.create_user(username='foundation-other',email='other@example.test')
    response=client.patch('/api/auth/profile/',{'email':'new@example.test','first_name':'Test name','is_active':False,'is_staff':True,'username':'stolen'},format='json')
    assert response.status_code==200,response.data
    actor.refresh_from_db();other.refresh_from_db()
    assert actor.email=='new@example.test' and actor.first_name=='Test name'
    assert actor.is_active and not actor.is_staff and actor.username=='foundation-owner'
    assert other.email=='other@example.test'
    assert 'password' not in response.data

@pytest.mark.django_db
def test_profile_patch_invalid_email_keeps_old_value(actor,client):
    before=actor.email
    response=client.patch('/api/auth/profile/',{'email':'invalid'},format='json')
    assert response.status_code==400
    actor.refresh_from_db();assert actor.email==before

@pytest.mark.django_db
def test_password_change_requires_old_password_and_matching_confirmation(actor,client):
    for payload in [
        {'current_password':'wrong','new_password':'Different-pass-2','new_password_confirm':'Different-pass-2'},
        {'current_password':'Current-pass-1','new_password':'Different-pass-2','new_password_confirm':'not-matching'},
        {'current_password':'Current-pass-1','new_password':'short','new_password_confirm':'short'},
    ]:
        response=client.post('/api/auth/change-password/',payload,format='json')
        assert response.status_code==400,response.data
        actor.refresh_from_db();assert actor.check_password('Current-pass-1')

@pytest.mark.django_db
def test_password_change_invalidates_refreshes_and_clears_cookie(actor,client):
    token=RefreshToken.for_user(actor)
    response=client.post('/api/auth/change-password/',{'current_password':'Current-pass-1','new_password':'Different-pass-2','new_password_confirm':'Different-pass-2'},format='json')
    assert response.status_code==200,response.data
    actor.refresh_from_db();assert actor.check_password('Different-pass-2')
    assert not actor.check_password('Current-pass-1')
    assert BlacklistedToken.objects.filter(token__jti=token['jti']).exists()
    assert response.cookies['testhub_refresh']['max-age']==0
    assert 'password' not in response.data

@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize('transport', ['body', 'cookie'])
def test_password_change_rejects_refresh_validated_before_its_user_lock(actor, client, monkeypatch, transport):
    raw_refresh = str(RefreshToken.for_user(actor))
    refreshing_client = APIClient()
    if transport == 'cookie':
        refreshing_client.cookies['testhub_refresh'] = raw_refresh
    payload = {'refresh': raw_refresh} if transport == 'body' else {}
    original_init = RefreshToken.__init__
    password_changed = []

    def change_password_after_initial_validation(token, encoded=None, *args, **kwargs):
        original_init(token, encoded, *args, **kwargs)
        if encoded == raw_refresh and not password_changed:
            # The signed token has passed its initial blacklist check. Change
            # the password before this request can acquire the shared user lock.
            password_changed.append(True)
            changed = client.post('/api/auth/change-password/', {
                'current_password': 'Current-pass-1',
                'new_password': 'Different-pass-2',
                'new_password_confirm': 'Different-pass-2',
            }, format='json')
            assert changed.status_code == 200, changed.data

    monkeypatch.setattr(RefreshToken, '__init__', change_password_after_initial_validation)
    response = refreshing_client.post('/api/auth/token/refresh/', payload, format='json')
    assert password_changed == [True]
    assert response.status_code == 401, response.data
    assert 'access' not in response.data and 'refresh' not in response.data
    assert response.cookies['testhub_refresh']['max-age'] == 0


@pytest.mark.django_db(transaction=True)
def test_refresh_rotation_checks_token_and_issues_tokens_under_the_user_lock(actor, monkeypatch):
    raw_refresh = str(RefreshToken.for_user(actor))
    locked_users = []
    original_lock = QuerySet.select_for_update
    original_validate = TokenRefreshSerializer.validate

    def track_lock(queryset, *args, **kwargs):
        result = original_lock(queryset, *args, **kwargs)
        if queryset.model is User:
            assert connection.in_atomic_block
            locked_users.append(result.query.select_for_update)
        return result

    def validate_under_lock(serializer, attrs):
        assert connection.in_atomic_block
        assert locked_users == [True]
        return original_validate(serializer, attrs)

    monkeypatch.setattr(QuerySet, 'select_for_update', track_lock)
    monkeypatch.setattr(TokenRefreshSerializer, 'validate', validate_under_lock)
    response = APIClient().post('/api/auth/token/refresh/', {'refresh': raw_refresh}, format='json')
    assert response.status_code == 200, response.data
    assert 'access' in response.data and 'refresh' not in response.data
    assert response.cookies['testhub_refresh'].value != raw_refresh


@pytest.mark.django_db
@pytest.mark.parametrize('transport', ['body', 'cookie'])
def test_password_change_revokes_a_rotation_completed_before_it(actor, client, transport):
    raw_refresh = str(RefreshToken.for_user(actor))
    refreshing_client = APIClient()
    if transport == 'cookie':
        refreshing_client.cookies['testhub_refresh'] = raw_refresh
    payload = {'refresh': raw_refresh} if transport == 'body' else {}
    rotated = refreshing_client.post('/api/auth/token/refresh/', payload, format='json')
    assert rotated.status_code == 200, rotated.data
    rotated_refresh = rotated.cookies['testhub_refresh'].value
    assert rotated_refresh != raw_refresh

    changed = client.post('/api/auth/change-password/', {
        'current_password': 'Current-pass-1',
        'new_password': 'Different-pass-2',
        'new_password_confirm': 'Different-pass-2',
    }, format='json')
    assert changed.status_code == 200, changed.data
    denied = APIClient().post('/api/auth/token/refresh/', {'refresh': rotated_refresh}, format='json')
    assert denied.status_code == 401
    assert denied.cookies['testhub_refresh']['max-age'] == 0


@pytest.mark.django_db(transaction=True)
def test_password_login_rechecks_old_password_after_interleaved_password_change(actor, client, monkeypatch):
    from apps.users.serializers import LoginSerializer

    original_validate = LoginSerializer.validate
    changes = []

    def validate_then_change_password(serializer, attrs):
        validated = original_validate(serializer, attrs)
        changed = client.post('/api/auth/change-password/', {
            'current_password': 'Current-pass-1',
            'new_password': 'Different-pass-2',
            'new_password_confirm': 'Different-pass-2',
        }, format='json')
        changes.append(changed.status_code)
        assert changed.status_code == status.HTTP_200_OK, changed.data
        return validated

    monkeypatch.setattr(LoginSerializer, 'validate', validate_then_change_password)
    response = APIClient().post('/api/auth/login/', {
        'username': actor.username,
        'password': 'Current-pass-1',
    }, format='json')

    assert changes == [status.HTTP_200_OK]
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert 'access' not in response.data
    assert 'testhub_refresh' not in response.cookies
    actor.refresh_from_db()
    assert actor.check_password('Different-pass-2')


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize('flow', ['password', 'sms', 'legacy-register', 'sso'])
def test_password_sms_and_sso_token_issuance_share_the_user_lock(actor, monkeypatch, flow):
    from apps.users import views

    lock_calls = []
    issued_user_ids = []
    expected_user_id = actor.pk
    original_lock = QuerySet.select_for_update
    original_for_user = RefreshToken.for_user

    def track_lock(queryset, *args, **kwargs):
        result = original_lock(queryset, *args, **kwargs)
        if queryset.model is User:
            assert connection.in_atomic_block
            lock_calls.append(result.query.select_for_update)
        return result

    def track_for_user(token_class, user):
        assert connection.in_atomic_block
        issued_user_ids.append(user.pk)
        return original_for_user(user)

    monkeypatch.setattr(QuerySet, 'select_for_update', track_lock)
    monkeypatch.setattr(RefreshToken, 'for_user', classmethod(track_for_user))

    if flow == 'password':
        response = APIClient().post('/api/auth/login/', {
            'username': actor.username,
            'password': 'Current-pass-1',
        }, format='json')
    elif flow == 'sms':
        actor.phone = '13800138000'
        actor.save(update_fields=['phone'])

        def validate_sms(*args):
            assert not connection.in_atomic_block
            return True, ''

        monkeypatch.setattr(views, 'validate_verify_code', validate_sms)
        response = APIClient().post('/api/auth/sms-login/', {
            'phone': actor.phone,
            'verify_code_token': 'verified-token',
            'verify_code': '123456',
        }, format='json')
    elif flow == 'legacy-register':
        phone = '13800138001'

        def validate_registration_sms(*args):
            assert not connection.in_atomic_block
            return True, ''

        monkeypatch.setattr('apps.users.sms.validate_verify_code', validate_registration_sms)
        response = APIClient().post('/api/auth/test-register/', {
            'username': 'foundation-legacy-registration',
            'email': 'legacy-registration@example.test',
            'password': 'Legacy-pass-4',
            'phone': phone,
            'verify_code_token': 'registration-proof',
            'verify_code': '123456',
        }, format='json')
        expected_user_id = response.json().get('user', {}).get('id')
    else:
        class OneShotRedis:
            def getdel(self, key):
                assert not connection.in_atomic_block
                assert key == 'exchange:one-shot-code'
                return str(actor.pk).encode('ascii')

        monkeypatch.setattr(views, 'get_redis', lambda: OneShotRedis())
        response = APIClient().post('/api/auth/exchange-token/', {
            'action': 'redeem',
            'code': 'one-shot-code',
        }, format='json')

    payload = response.data if hasattr(response, 'data') else response.json()
    assert response.status_code == status.HTTP_200_OK, payload
    assert lock_calls[-1] is True
    assert len(lock_calls) == (2 if flow == 'legacy-register' else 1)
    assert issued_user_ids == [expected_user_id]
    assert 'access' in payload


@pytest.mark.django_db(transaction=True)
def test_password_change_waiter_rechecks_account_budget_before_password_check(actor, monkeypatch):
    from apps.users import views
    from apps.users.serializers import ChangePasswordSerializer

    first_ip = '198.51.100.51'
    waiting_ip = '198.51.100.52'
    outer = APIClient()
    outer.force_authenticate(actor)
    competing = APIClient()
    competing.force_authenticate(actor)
    budget_checks = []
    checked_passwords = []
    recorded_in_atomic = []
    competing_responses = []
    waiting_request_injected = False
    original_lock = views.locked_active_user
    original_budget_check = views._password_change_budget_exhausted
    original_is_valid = ChangePasswordSerializer.is_valid
    original_record_failure = views._record_password_change_failure

    def track_budget_check(*args):
        blocked = original_budget_check(*args)
        budget_checks.append((blocked, connection.in_atomic_block))
        return blocked

    def track_is_valid(serializer, *args, **kwargs):
        checked_passwords.append(serializer.initial_data.get('current_password'))
        return original_is_valid(serializer, *args, **kwargs)

    def track_record_failure(*args):
        recorded_in_atomic.append(connection.in_atomic_block)
        return original_record_failure(*args)

    @contextmanager
    def interleave_before_lock(user_id):
        nonlocal waiting_request_injected
        if not waiting_request_injected:
            waiting_request_injected = True
            assert budget_checks == [(False, False)]
            response = competing.post('/api/auth/change-password/', {
                'current_password': 'wrong-password',
                'new_password': 'Different-pass-2',
                'new_password_confirm': 'Different-pass-2',
            }, format='json', REMOTE_ADDR=first_ip)
            competing_responses.append(response.status_code)
        with original_lock(user_id) as user:
            yield user

    monkeypatch.setattr(views, '_password_change_budget_exhausted', track_budget_check)
    monkeypatch.setattr(views, 'locked_active_user', interleave_before_lock)
    monkeypatch.setattr(views, '_record_password_change_failure', track_record_failure)
    monkeypatch.setattr(ChangePasswordSerializer, 'is_valid', track_is_valid)
    with override_settings(
        AUTH_PASSWORD_CHANGE_ACCOUNT_FAILURE_LIMIT=1,
        AUTH_PASSWORD_CHANGE_IP_FAILURE_LIMIT=5,
        AUTH_PASSWORD_CHANGE_FAILURE_WINDOW_SECONDS=300,
    ):
        response = outer.post('/api/auth/change-password/', {
            'current_password': 'Current-pass-1',
            'new_password': 'Different-pass-2',
            'new_password_confirm': 'Different-pass-2',
        }, format='json', REMOTE_ADDR=waiting_ip)

    assert competing_responses == [status.HTTP_400_BAD_REQUEST]
    assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS
    assert budget_checks == [
        (False, False),
        (False, False),
        (False, True),
        (True, True),
    ]
    assert recorded_in_atomic == [True]
    assert checked_passwords == ['wrong-password']


@pytest.mark.django_db
@override_settings(
    AUTH_PASSWORD_CHANGE_ACCOUNT_FAILURE_LIMIT=2,
    AUTH_PASSWORD_CHANGE_IP_FAILURE_LIMIT=10,
    AUTH_PASSWORD_CHANGE_FAILURE_WINDOW_SECONDS=300,
)
def test_password_change_failure_budget_follows_account_across_ip_rotation(actor):
    from apps.users import views

    api = APIClient()
    api.force_authenticate(actor)
    invalid_confirmation = api.post('/api/auth/change-password/', {
        'current_password': 'Current-pass-1',
        'new_password': 'Different-pass-2',
        'new_password_confirm': 'not-matching',
    }, format='json', REMOTE_ADDR='198.51.100.10')
    assert invalid_confirmation.status_code == status.HTTP_400_BAD_REQUEST

    for address in ('198.51.100.11', '198.51.100.12'):
        failed = api.post('/api/auth/change-password/', {
            'current_password': 'wrong-password',
            'new_password': 'Different-pass-2',
            'new_password_confirm': 'Different-pass-2',
        }, format='json', REMOTE_ADDR=address)
        assert failed.status_code == status.HTTP_400_BAD_REQUEST

    blocked = api.post('/api/auth/change-password/', {
        'current_password': 'Current-pass-1',
        'new_password': 'Different-pass-2',
        'new_password_confirm': 'Different-pass-2',
    }, format='json', REMOTE_ADDR='198.51.100.13')
    assert blocked.status_code == status.HTTP_429_TOO_MANY_REQUESTS
    assert blocked['Retry-After'] == '300'
    account_key, _ = views._password_change_attempt_keys(
        RequestFactory().post('/api/auth/change-password/'), actor.pk,
    )
    assert cache.get(account_key) == 2
    actor.refresh_from_db()
    assert actor.check_password('Current-pass-1')


@pytest.mark.django_db
@override_settings(
    AUTH_PASSWORD_CHANGE_ACCOUNT_FAILURE_LIMIT=10,
    AUTH_PASSWORD_CHANGE_IP_FAILURE_LIMIT=2,
    AUTH_PASSWORD_CHANGE_FAILURE_WINDOW_SECONDS=300,
)
def test_password_change_ip_budget_is_shared_across_accounts(actor):
    other = User.objects.create_user(username='foundation-other-password', password='Other-pass-2')
    clients = []
    for user in (actor, other):
        api = APIClient()
        api.force_authenticate(user)
        clients.append(api)

    for api in clients:
        failed = api.post('/api/auth/change-password/', {
            'current_password': 'wrong-password',
            'new_password': 'Different-pass-2',
            'new_password_confirm': 'Different-pass-2',
        }, format='json', REMOTE_ADDR='198.51.100.20')
        assert failed.status_code == status.HTTP_400_BAD_REQUEST

    blocked = clients[1].post('/api/auth/change-password/', {
        'current_password': 'Other-pass-2',
        'new_password': 'Different-pass-2',
        'new_password_confirm': 'Different-pass-2',
    }, format='json', REMOTE_ADDR='198.51.100.20')
    assert blocked.status_code == status.HTTP_429_TOO_MANY_REQUESTS


@pytest.mark.django_db
@override_settings(
    AUTH_PASSWORD_CHANGE_ACCOUNT_FAILURE_LIMIT=5,
    AUTH_PASSWORD_CHANGE_IP_FAILURE_LIMIT=5,
    AUTH_PASSWORD_CHANGE_FAILURE_WINDOW_SECONDS=300,
)
def test_successful_password_change_clears_failure_counters_and_valid_change_works(actor):
    from apps.users import views

    api = APIClient()
    api.force_authenticate(actor)
    address = '198.51.100.30'
    failed = api.post('/api/auth/change-password/', {
        'current_password': 'wrong-password',
        'new_password': 'Different-pass-2',
        'new_password_confirm': 'Different-pass-2',
    }, format='json', REMOTE_ADDR=address)
    assert failed.status_code == status.HTTP_400_BAD_REQUEST

    request = RequestFactory().post('/api/auth/change-password/', REMOTE_ADDR=address)
    account_key, ip_key = views._password_change_attempt_keys(request, actor.pk)
    assert cache.get(account_key) == cache.get(ip_key) == 1

    changed = api.post('/api/auth/change-password/', {
        'current_password': 'Current-pass-1',
        'new_password': 'Different-pass-2',
        'new_password_confirm': 'Different-pass-2',
    }, format='json', REMOTE_ADDR=address)
    assert changed.status_code == status.HTTP_200_OK, changed.data
    assert cache.get(account_key) is None
    assert cache.get(ip_key) is None

    changed_again = api.post('/api/auth/change-password/', {
        'current_password': 'Different-pass-2',
        'new_password': 'Another-pass-3',
        'new_password_confirm': 'Another-pass-3',
    }, format='json', REMOTE_ADDR=address)
    assert changed_again.status_code == status.HTTP_200_OK, changed_again.data


@pytest.mark.django_db
@override_settings(
    AUTH_PASSWORD_CHANGE_ACCOUNT_FAILURE_LIMIT=1,
    AUTH_PASSWORD_CHANGE_IP_FAILURE_LIMIT=1,
    AUTH_PASSWORD_CHANGE_FAILURE_WINDOW_SECONDS=1,
)
def test_password_change_failure_budget_expires_and_recovers(actor):
    api = APIClient()
    api.force_authenticate(actor)
    payload = {
        'current_password': 'wrong-password',
        'new_password': 'Different-pass-2',
        'new_password_confirm': 'Different-pass-2',
    }
    assert api.post(
        '/api/auth/change-password/', payload, format='json', REMOTE_ADDR='198.51.100.40',
    ).status_code == status.HTTP_400_BAD_REQUEST
    assert api.post(
        '/api/auth/change-password/', payload, format='json', REMOTE_ADDR='198.51.100.40',
    ).status_code == status.HTTP_429_TOO_MANY_REQUESTS

    time.sleep(1.1)
    recovered = api.post(
        '/api/auth/change-password/', payload, format='json', REMOTE_ADDR='198.51.100.40',
    )
    assert recovered.status_code == status.HTTP_400_BAD_REQUEST


def test_password_change_ip_budget_reserves_concurrent_attempts():
    from apps.users import views

    ip_key = 'auth:password-change:fail:ip:reservation-test'
    limit = 3
    callers = 12
    barrier = Barrier(callers, timeout=5)

    def reserve():
        barrier.wait()
        return views._reserve_password_change_ip_budget(ip_key, limit, 60)

    with ThreadPoolExecutor(max_workers=callers) as executor:
        reservations = list(executor.map(lambda _index: reserve(), range(callers)))

    accepted = [key for key, allowed in reservations if allowed]
    assert len(accepted) == limit
    assert len(set(accepted)) == 1
    assert cache.get(accepted[0]) == limit
    for key in accepted:
        views._release_password_change_ip_reservation(key)
    assert cache.get(accepted[0]) == 0


def test_password_change_old_ip_release_cannot_touch_the_default_next_window(monkeypatch):
    from apps.users import views

    epoch = time.time()
    clock = [epoch]
    monkeypatch.setattr(time, 'time', lambda: clock[0])
    ip_key = 'auth:password-change:fail:ip:default-window-generation'
    seed_key, allowed = views._reserve_password_change_ip_budget(ip_key, 1, 300)
    assert allowed
    views._release_password_change_ip_reservation(seed_key)

    clock[0] = epoch + 299.95
    old_key, allowed = views._reserve_password_change_ip_budget(ip_key, 1, 300)
    assert allowed
    clock[0] = epoch + 300.05
    new_key, allowed = views._reserve_password_change_ip_budget(ip_key, 1, 300)
    assert allowed
    assert old_key != new_key

    clock[0] = epoch + 300.10
    views._release_password_change_ip_reservation(old_key)
    assert cache.get(new_key) == 1
    _, extra_allowed = views._reserve_password_change_ip_budget(ip_key, 1, 300)
    assert extra_allowed is False
    assert cache.get(new_key) == 1
    views._release_password_change_ip_reservation(new_key)
    _, recovered = views._reserve_password_change_ip_budget(ip_key, 1, 300)
    assert recovered is True


def test_password_change_ip_reservation_retries_if_its_generation_expires_during_acquisition(monkeypatch):
    from apps.users import views

    clock = [time.time()]
    monkeypatch.setattr(time, 'time', lambda: clock[0])
    increment = views._increment_rate_limit_counter
    obsolete = []

    def expire_after_increment(key, window):
        count = increment(key, window)
        if not obsolete:
            obsolete.append(key)
            clock[0] += window + 0.01
        return count

    monkeypatch.setattr(views, '_increment_rate_limit_counter', expire_after_increment)
    ip_key = 'auth:password-change:fail:ip:expire-during-acquisition'
    reservation, allowed = views._reserve_password_change_ip_budget(ip_key, 1, 300)
    assert allowed is True
    assert reservation != obsolete[0]
    assert cache.get(reservation) == 1
    _, extra_allowed = views._reserve_password_change_ip_budget(ip_key, 1, 300)
    assert extra_allowed is False
    assert cache.get(reservation) == 1


def test_password_change_ip_failure_budget_survives_pending_generation_rotation(monkeypatch):
    from apps.users import views

    epoch = time.time()
    clock = [epoch]
    monkeypatch.setattr(time, 'time', lambda: clock[0])
    ip_key = 'auth:password-change:fail:ip:failures-survive-generation'
    reservation, allowed = views._reserve_password_change_ip_budget(ip_key, 1, 300)
    assert allowed
    views._release_password_change_ip_reservation(reservation)
    clock[0] = epoch + 299.95
    cache.set(ip_key, 1, timeout=300)
    clock[0] = epoch + 300.05

    next_reservation, allowed = views._reserve_password_change_ip_budget(ip_key, 1, 300)
    assert allowed is False
    assert next_reservation != reservation
    assert cache.get(ip_key) == 1
    assert cache.get(next_reservation) == 0

    clock[0] = epoch + 599.96
    _, recovered = views._reserve_password_change_ip_budget(ip_key, 1, 300)
    assert recovered is True


def test_password_change_failure_counters_use_atomic_increments():
    from apps.users import views

    account_key = 'auth:password-change:fail:user:concurrency-test'
    ip_key = 'auth:password-change:fail:ip:concurrency-test'
    attempts = 32
    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(
            lambda _index: views._record_password_change_failure(
                account_key, ip_key, attempts + 1, attempts + 1, 60,
            ),
            range(attempts),
        ))

    assert all(results)
    assert cache.get(account_key) == attempts
    assert cache.get(ip_key) == attempts


@pytest.mark.django_db
def test_refresh_without_a_user_claim_is_rejected_and_cookie_is_cleared(actor):
    refresh = RefreshToken.for_user(actor)
    del refresh['user_id']
    response = APIClient().post('/api/auth/token/refresh/', {'refresh': str(refresh)}, format='json')
    assert response.status_code == 401
    assert response.cookies['testhub_refresh']['max-age'] == 0


@pytest.mark.django_db
def test_anonymous_profile_and_password_writes_denied():
    api=APIClient()
    assert api.patch('/api/auth/profile/',{'first_name':'blocked'},format='json').status_code in (401,403)
    assert api.post('/api/auth/change-password/',{},format='json').status_code in (401,403)

@override_settings(CAPTCHA_MAX_ATTEMPTS=3)
def test_atomic_captcha_attempt_budget_consumption_and_expiry(monkeypatch):
    import fakeredis  # Installed by requirements-test.txt; executes the real Lua script in memory.
    from apps.users import captcha
    redis=fakeredis.FakeRedis()
    monkeypatch.setattr(captcha,'get_redis',lambda:redis)
    redis.setex('captcha:bounded',60,'ABCD')
    assert not captcha.validate_captcha('bounded','wrong')
    assert not captcha.validate_captcha('bounded','wrong')
    assert not captcha.validate_captcha('bounded','wrong')
    assert not captcha.validate_captcha('bounded','ABCD')
    assert redis.get('captcha:bounded') is None
    redis.setex('captcha:one-use',60,'ABCD')
    assert captcha.validate_captcha('one-use','abcd')
    assert not captcha.validate_captcha('one-use','ABCD')
    assert not captcha.validate_captcha('expired','ABCD')

@override_settings(AUTH_CAPTCHA_RATE_PER_MINUTE=2)
def test_captcha_generation_ip_rate_limit_prevents_more_work(monkeypatch):
    from apps.users import views
    create=Mock(return_value={'token':'fake-token','image':'fake-image'})
    monkeypatch.setattr(views,'create_captcha',create)
    api=APIClient(REMOTE_ADDR='192.0.2.11')
    assert api.get('/api/auth/captcha/').status_code==200
    assert api.get('/api/auth/captcha/').status_code==200
    third=api.get('/api/auth/captcha/')
    assert third.status_code==429 and third['Retry-After']=='60'
    assert create.call_count==2

@override_settings(AUTH_SMS_RATE_PER_MINUTE=1)
def test_sms_code_rate_limit_also_bounds_invalid_guesses(monkeypatch):
    from apps.users import views
    send=Mock()
    monkeypatch.setattr(views,'send_register_verify_code',send)
    api=APIClient(REMOTE_ADDR='192.0.2.12')
    assert api.post('/api/auth/send-register-code/',{},format='json').status_code==400
    assert api.post('/api/auth/send-register-code/',{},format='json').status_code==429
    send.assert_not_called()

@pytest.mark.django_db
def test_version_relation_update_really_changes_projects_and_preserves_read_dto(actor,client):
    old=Project.objects.create(name='Old',owner=actor)
    new=Project.objects.create(name='New',owner=actor)
    version=Version.objects.create(name='Release',created_by=actor);version.projects.add(old)
    response=client.patch(f'/api/versions/{version.pk}/',{'name':'Updated','project_ids':[new.pk]},format='json')
    assert response.status_code==200,response.data
    assert list(version.projects.values_list('pk',flat=True))==[new.pk]
    assert response.data['projects']==[{'id':new.pk,'name':'New'}]
    assert 'testcases_count' in response.data and 'created_by' in response.data

@pytest.mark.django_db
def test_version_relation_update_rejects_foreign_or_duplicate_targets_atomically(actor,client):
    own=Project.objects.create(name='Own',owner=actor)
    other=User.objects.create_user(username='foreign-version-owner')
    foreign=Project.objects.create(name='Foreign',owner=other)
    version=Version.objects.create(name='Before',created_by=actor);version.projects.add(own)
    for ids,expected in [([foreign.pk],403),([own.pk,own.pk],400),([],400),([99999],400)]:
        response=client.patch(f'/api/versions/{version.pk}/',{'name':'Unexpected','project_ids':ids},format='json')
        assert response.status_code==expected,response.data
        version.refresh_from_db();assert version.name=='Before'
        assert list(version.projects.values_list('pk',flat=True))==[own.pk]

@pytest.mark.django_db
def test_project_member_add_by_username_is_validated_and_safe(actor,client):
    project=Project.objects.create(name='Team',owner=actor)
    member=User.objects.create_user(username='new-teammate',phone='13900000001')
    response=client.post(f'/api/projects/{project.pk}/members/add/',{'username':member.username,'role':'tester'},format='json')
    assert response.status_code==201,response.data
    assert response.data['user']['id']==member.pk and response.data['role']=='tester'
    assert 'phone' not in response.data['user'] and 'is_staff' not in response.data['user']
    assert client.post(f'/api/projects/{project.pk}/members/add/',{'username':member.username},format='json').status_code==400
    assert client.post(f'/api/projects/{project.pk}/members/add/',{'username':'missing-account'},format='json').status_code==400
    assert client.post(f'/api/projects/{project.pk}/members/add/',{'user_id':999999},format='json').status_code==400
    assert ProjectMember.objects.filter(project=project,user=member).count()==1

@pytest.mark.django_db
def test_project_capabilities_and_mutations_match_owner_writer_viewer(actor):
    project=Project.objects.create(name='Capabilities',owner=actor)
    viewer=User.objects.create_user(username='cap-viewer')
    writer=User.objects.create_user(username='cap-writer')
    staff=User.objects.create_user(username='cap-staff',is_staff=True)
    target=User.objects.create_user(username='cap-target')
    ProjectMember.objects.create(project=project,user=viewer,role='viewer')
    ProjectMember.objects.create(project=project,user=writer,role='tester')
    api=APIClient()
    for user,manage,write in [(viewer,False,False),(writer,False,True),(actor,True,True),(staff,True,True)]:
        api.force_authenticate(user)
        detail=api.get(f'/api/projects/{project.pk}/')
        assert detail.status_code==200
        assert detail.data['can_manage'] is manage and detail.data['can_write'] is write
        if not manage:
            assert api.post(f'/api/projects/{project.pk}/members/add/',{'username':target.username},format='json').status_code==403
    api.force_authenticate(staff)
    assert api.post(f'/api/projects/{project.pk}/members/add/',{'username':target.username},format='json').status_code==201

@pytest.mark.django_db
def test_environment_create_uses_route_scope_and_replaces_default_only_in_project(actor,client):
    project=Project.objects.create(name='Environment',owner=actor)
    elsewhere=Project.objects.create(name='Elsewhere',owner=actor)
    previous=ProjectEnvironment.objects.create(project=project,name='Before',base_url='https://example.test',is_default=True)
    foreign=ProjectEnvironment.objects.create(project=elsewhere,name='Keep',base_url='https://example.test',is_default=True)
    response=client.post(f'/api/projects/{project.pk}/environments/',{'project':elsewhere.pk,'name':'New','base_url':'https://example.test/new','is_default':True},format='json')
    assert response.status_code==201,response.data
    assert response.data['project']==project.pk
    previous.refresh_from_db();foreign.refresh_from_db()
    assert not previous.is_default and foreign.is_default
