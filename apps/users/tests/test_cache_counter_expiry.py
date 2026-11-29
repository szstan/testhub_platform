"""Expiry-safe counters through native RedisCache instances and default proxies."""
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock, patch

import fakeredis
import pytest
import redis
from django.contrib.auth import get_user_model
from django.core.cache import cache as default_cache, caches
from django.core.cache.backends.locmem import LocMemCache
from django.core.cache.backends.redis import RedisCacheClient
from django.test import override_settings
from rest_framework.test import APIClient

from apps.users import views
from apps.users.cache_counters import release_window_reservation
from apps.users.serializers import ChangePasswordSerializer


@pytest.fixture(params=['instance', 'proxy'])
def redis_budget_backend(request, monkeypatch):
    server = fakeredis.FakeRedis()
    configuration = {'default': {
        'BACKEND': 'django.core.cache.backends.redis.RedisCache',
        'LOCATION': 'redis://offline.invalid/0',
        'KEY_PREFIX': 'counter-expiry-tests',
    }}
    try:
        with override_settings(CACHES=configuration):
            # Patch the client class so ConnectionProxy worker threads use the
            # same in-memory command engine as the main thread.
            monkeypatch.setattr(RedisCacheClient, 'get_client', lambda *args, **kwargs: server)
            backend = caches['default']
            monkeypatch.setattr(views, 'cache', backend if request.param == 'instance' else default_cache)
            yield backend, server
    finally:
        server.close()


def test_native_counter_preserves_window_ttl_and_repairs_persistent_values(redis_budget_backend):
    backend, server = redis_budget_backend
    key = 'auth:expiry:increment'
    raw = backend.make_key(key)
    assert views._increment_rate_limit_counter(key, 90) == 1
    assert 0 < server.pttl(raw) <= 90_000
    server.pexpire(raw, 12_345)
    assert views._increment_rate_limit_counter(key, 90) == 2
    assert 0 < server.pttl(raw) <= 12_345

    backend.set(key, 4, timeout=None)
    assert server.ttl(raw) == -1
    assert views._increment_rate_limit_counter(key, 90) == 5
    assert 0 < server.pttl(raw) <= 90_000


@pytest.mark.parametrize('raw_value', ['not-int', '1.5', '-1', '9007199254740991'])
def test_native_counter_rejects_invalid_values_without_mutation(redis_budget_backend, raw_value):
    backend, server = redis_budget_backend
    key = 'auth:expiry:invalid-value'
    raw = backend.make_key(key)
    server.set(raw, raw_value, ex=300)
    with pytest.raises(redis.RedisError):
        views._increment_rate_limit_counter(key, 300)
    assert server.get(raw) == raw_value.encode('ascii')
    assert 0 < server.pttl(raw) <= 300_000


@pytest.mark.parametrize('existing', [False, True])
def test_ttl_read_failure_cannot_partially_write_a_counter(redis_budget_backend, monkeypatch, existing):
    backend, server = redis_budget_backend
    key = 'auth:expiry:ttl-failure'
    raw = backend.make_key(key)
    if existing:
        backend.set(key, 4, timeout=90)
    previous_value, previous_ttl = server.get(raw), server.pttl(raw)
    evaluate = server.eval
    injected = []

    def fail_ttl_read(script, key_count, *arguments):
        marker = "redis.call('PTTL', KEYS[1])"
        assert script.count(marker) == 1
        injected.append(True)
        fault = "(function() error('injected TTL read failure') end)()"
        return evaluate(script.replace(marker, fault, 1), key_count, *arguments)

    monkeypatch.setattr(server, 'eval', fail_ttl_read)
    with pytest.raises(redis.RedisError):
        views._increment_rate_limit_counter(key, 300)
    assert injected == [True]
    assert server.get(raw) == previous_value
    if existing:
        assert 0 < server.pttl(raw) <= previous_ttl
    else:
        assert server.ttl(raw) == -2


def test_native_counter_uses_cache_key_prefix_and_primary_connection(redis_budget_backend):
    backend, server = redis_budget_backend
    requests = []

    def primary_client(key=None, *, write=False):
        requests.append(write)
        return server

    with patch.object(backend._cache, 'get_client', side_effect=primary_client):
        assert views._increment_rate_limit_counter('auth:expiry:primary', 90) == 1
        views._release_password_change_ip_reservation('auth:expiry:primary')
    assert requests == [True, True]
    assert server.get(backend.make_key('auth:expiry:primary')) == b'0'


def test_native_counter_never_uses_the_non_atomic_exists_path(redis_budget_backend):
    backend, server = redis_budget_backend
    with patch.object(server, 'exists', side_effect=AssertionError('Separate EXISTS is unsafe')) as exists:
        reservation, allowed = views._reserve_password_change_ip_budget('auth:expiry:no-exists', 1, 300)
        assert allowed
        views._release_password_change_ip_reservation(reservation)
    exists.assert_not_called()
    assert backend.get(reservation) == 0
    assert server.ttl(backend.make_key(reservation)) > 0


def test_releasing_a_missing_reservation_never_recreates_it(redis_budget_backend):
    backend, server = redis_budget_backend
    key = 'auth:expiry:missing'
    views._release_password_change_ip_reservation(key)
    assert server.get(backend.make_key(key)) is None
    assert server.ttl(backend.make_key(key)) == -2


def test_release_expired_at_atomic_entry_keeps_next_generation_intact(redis_budget_backend, monkeypatch):
    backend, server = redis_budget_backend
    ip_key = 'auth:expiry:late-release'
    previous, allowed = views._reserve_password_change_ip_budget(ip_key, 1, 300)
    assert allowed
    previous_raw = backend.make_key(previous)
    generation_raw = backend.make_key(f'{ip_key}:pending:generation')
    evaluate = server.eval
    expired = []

    def expire_before_atomic(script, key_count, *arguments):
        if arguments[0] == previous_raw and not expired:
            expired.append(True)
            server.pexpire(generation_raw, 0)
            server.pexpire(previous_raw, 0)
            time.sleep(0.02)
            assert server.get(generation_raw) is None
            assert server.get(previous_raw) is None
        return evaluate(script, key_count, *arguments)

    monkeypatch.setattr(server, 'eval', expire_before_atomic)
    views._release_password_change_ip_reservation(previous)
    assert expired
    assert server.get(previous_raw) is None
    assert server.ttl(previous_raw) == -2
    current, allowed = views._reserve_password_change_ip_budget(ip_key, 1, 300)
    assert allowed
    assert current != previous
    views._release_password_change_ip_reservation(previous)
    assert backend.get(current) == 1
    _, extra_allowed = views._reserve_password_change_ip_budget(ip_key, 1, 300)
    assert extra_allowed is False


def test_acquisition_expiry_retry_leaves_only_bounded_old_counters(redis_budget_backend, monkeypatch):
    backend, server = redis_budget_backend
    ip_key = 'auth:expiry:acquire'
    previous, allowed = views._reserve_password_change_ip_budget(ip_key, 1, 300)
    assert allowed
    views._release_password_change_ip_reservation(previous)
    previous_raw = backend.make_key(previous)
    generation_raw = backend.make_key(f'{ip_key}:pending:generation')
    evaluate = server.eval
    expired = []

    def expire_before_atomic(script, key_count, *arguments):
        if arguments[0] == previous_raw and not expired:
            expired.append(True)
            server.pexpire(generation_raw, 0)
            server.pexpire(previous_raw, 0)
            time.sleep(0.02)
            assert server.get(generation_raw) is None
            assert server.get(previous_raw) is None
        return evaluate(script, key_count, *arguments)

    monkeypatch.setattr(server, 'eval', expire_before_atomic)
    current, allowed = views._reserve_password_change_ip_budget(ip_key, 1, 300)
    assert allowed
    assert expired
    assert current != previous
    assert backend.get(current) == 1
    assert server.ttl(previous_raw) != -1
    assert backend.get(previous, 0) == 0
    _, extra_allowed = views._reserve_password_change_ip_budget(ip_key, 1, 300)
    assert extra_allowed is False


@pytest.mark.parametrize('value', [0, -1])
def test_persistent_nonpositive_legacy_reservations_are_removed(redis_budget_backend, value):
    backend, server = redis_budget_backend
    key = 'auth:expiry:legacy-nonpositive'
    backend.set(key, value, timeout=None)
    views._release_password_change_ip_reservation(key)
    assert server.get(backend.make_key(key)) is None
    assert server.ttl(backend.make_key(key)) == -2


def test_persistent_positive_reservation_gets_bounded_ttl_and_never_goes_negative(redis_budget_backend):
    backend, server = redis_budget_backend
    key = 'auth:expiry:legacy-positive'
    raw = backend.make_key(key)
    backend.set(key, 2, timeout=None)
    assert release_window_reservation(views.cache, key, 37) == 1
    assert backend.get(key) == 1
    assert 0 < server.pttl(raw) <= 37_000
    assert release_window_reservation(views.cache, key, 37) == 0
    assert release_window_reservation(views.cache, key, 37) == 0
    assert backend.get(key) == 0
    assert 0 < server.pttl(raw) <= 37_000


def test_native_redis_reservation_budget_is_atomic_for_concurrent_callers(redis_budget_backend):
    backend, _server = redis_budget_backend
    ip_key = 'auth:expiry:concurrent'
    callers, limit = 12, 3
    barrier = Barrier(callers, timeout=5)

    def reserve(_index):
        barrier.wait()
        return views._reserve_password_change_ip_budget(ip_key, limit, 300)

    with ThreadPoolExecutor(max_workers=callers) as executor:
        reservations = list(executor.map(reserve, range(callers)))
    accepted = [key for key, allowed in reservations if allowed]
    assert len(accepted) == limit
    assert len(set(accepted)) == 1
    assert backend.get(accepted[0]) == limit
    for key in accepted:
        views._release_password_change_ip_reservation(key)
    assert backend.get(accepted[0]) == 0


def test_redis_script_failure_does_not_fall_back_to_unsafe_counter_commands(redis_budget_backend, monkeypatch):
    backend, server = redis_budget_backend
    unsafe = Mock(side_effect=AssertionError('Unsafe fallback'))
    monkeypatch.setattr(backend, 'incr', unsafe)
    monkeypatch.setattr(backend, 'decr', unsafe)
    monkeypatch.setattr(server, 'eval', Mock(side_effect=redis.ResponseError('NOPERM EVAL unavailable')))
    with pytest.raises(redis.ResponseError):
        views._increment_rate_limit_counter('auth:expiry:script-unavailable', 300)
    with pytest.raises(redis.ResponseError):
        views._release_password_change_ip_reservation('auth:expiry:script-unavailable')
    unsafe.assert_not_called()


@pytest.mark.django_db
def test_password_change_fails_closed_before_password_check_when_redis_scripts_fail(redis_budget_backend, monkeypatch):
    _backend, server = redis_budget_backend
    user = get_user_model().objects.create_user(username='cache-script-unavailable', password='Current-pass-1')
    client = APIClient()
    client.force_authenticate(user)
    validate = Mock(side_effect=AssertionError('Password check must not run'))
    monkeypatch.setattr(ChangePasswordSerializer, 'is_valid', validate)
    monkeypatch.setattr(server, 'eval', Mock(side_effect=redis.ResponseError('NOPERM EVAL unavailable')))
    response = client.post('/api/auth/change-password/', {
        'current_password': 'Current-pass-1',
        'new_password': 'Different-pass-2',
        'new_password_confirm': 'Different-pass-2',
    }, format='json')
    assert response.status_code == 503
    validate.assert_not_called()
    user.refresh_from_db()
    assert user.check_password('Current-pass-1')


def test_local_cache_counter_compatibility_is_preserved(monkeypatch):
    backend = LocMemCache('auth-counter-local-fallback', {'TIMEOUT': 300})
    monkeypatch.setattr(views, 'cache', backend)
    assert views._increment_rate_limit_counter('auth:expiry:local', 30) == 1
    assert views._increment_rate_limit_counter('auth:expiry:local', 30) == 2
    views._release_password_change_ip_reservation('auth:expiry:local')
    assert backend.get('auth:expiry:local') == 1
    backend.delete('auth:expiry:local')
    views._release_password_change_ip_reservation('auth:expiry:local')
    assert backend.get('auth:expiry:local') is None
