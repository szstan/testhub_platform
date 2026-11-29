from hashlib import sha256
from unittest.mock import patch

import pytest
from django.db.migrations.loader import MigrationLoader
from django.test import override_settings
from django.urls import include, path
from rest_framework.test import APIClient

from apps.projects.models import Project
from apps.testcases.models import TestCase, TestCaseSourceBinding, TestCaseSyncProfile
from apps.testcases.sync import SyncSummary, TestCaseSyncError, sync_profile
from apps.testcases.tasks import sync_testcase_profile
from apps.users.models import User


urlpatterns = [path('api/testcases/', include('apps.testcases.urls'))]
pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def isolated_urls(settings):
    settings.ROOT_URLCONF = __name__


def make_client(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def test_credential_profile_is_admin_bound_and_writer_cannot_redirect_it():
    owner = User.objects.create_user(username='review-sync-owner')
    admin = User.objects.create_user(username='review-sync-admin', is_staff=True)
    project = Project.objects.create(name='Credential project', owner=owner)
    other_project = Project.objects.create(name='Other credential project', owner=owner)
    payload = {
        'project': project.pk,
        'name': 'Trusted repository',
        'provider': 'github',
        'repository_url': 'https://github.com/acme/cases',
        'token_env_ref': 'github',
        'branch': 'main',
        'path': 'tests',
    }

    response = make_client(admin).post('/api/testcases/sync-profiles/', payload, format='json')
    assert response.status_code == 201, response.data
    profile = TestCaseSyncProfile.objects.get(pk=response.data['id'])
    assert profile.credential_bound_by_id == admin.pk
    assert profile.has_valid_credential_binding()
    assert response.data['credential_bound_by']['id'] == admin.pk
    assert response.data['credential_binding_fingerprint'] == profile.credential_binding_fingerprint
    assert 'token_env_ref' not in response.data

    writer = make_client(owner)
    redirect_attempts = [
        {'project': other_project.pk},
        {'provider': 'gitlab'},
        {'repository_url': 'https://github.com/attacker/other'},
        {'api_base_url': 'https://attacker.example/api'},
        {'token_env_ref': 'gitlab'},
        {'branch': 'attacker'},
        {'path': 'private'},
    ]
    for change in redirect_attempts:
        denied = writer.patch(
            f'/api/testcases/sync-profiles/{profile.pk}/', change, format='json',
        )
        assert denied.status_code == 403, (change, denied.data)
        profile.refresh_from_db()
        assert profile.has_valid_credential_binding()
        assert profile.project_id == project.pk
        assert profile.provider == 'github'
        assert profile.repository_url == payload['repository_url']
        assert profile.api_base_url == ''
        assert profile.token_env_ref == 'github'
        assert profile.branch == 'main'
        assert profile.path == 'tests'

    renamed = writer.patch(
        f'/api/testcases/sync-profiles/{profile.pk}/', {'name': 'Trusted repository alias'},
        format='json',
    )
    assert renamed.status_code == 200, renamed.data
    profile.refresh_from_db()
    assert profile.name == 'Trusted repository alias'
    assert profile.has_valid_credential_binding()


def test_legacy_credential_profile_requires_admin_save_and_worker_checks_acl(django_capture_on_commit_callbacks):
    owner = User.objects.create_user(username='review-legacy-owner')
    admin = User.objects.create_user(username='review-legacy-admin', is_staff=True)
    outsider = User.objects.create_user(username='review-legacy-outsider')
    project = Project.objects.create(name='Legacy credential project', owner=owner)
    profile = TestCaseSyncProfile.objects.create(
        project=project,
        name='Legacy repository',
        provider='github',
        repository_url='https://github.com/acme/legacy-cases',
        token_env_ref='github',
        created_by=owner,
    )
    assert not profile.has_valid_credential_binding()

    with patch('apps.testcases.sync._token') as token, patch('apps.testcases.sync._load_files') as load:
        with pytest.raises(TestCaseSyncError, match='管理员绑定'):
            sync_profile(profile, actor=owner)
    token.assert_not_called()
    load.assert_not_called()

    owner_client = make_client(owner)
    denied = owner_client.post(f'/api/testcases/sync-profiles/{profile.pk}/sync/')
    assert denied.status_code == 409, denied.data
    assert '管理员保存' in denied.data['error']

    admin_response = make_client(admin).patch(
        f'/api/testcases/sync-profiles/{profile.pk}/', {'name': 'Admin adopted legacy'},
        format='json',
    )
    assert admin_response.status_code == 200, admin_response.data
    profile.refresh_from_db()
    assert profile.credential_bound_by_id == admin.pk
    assert profile.has_valid_credential_binding()

    with patch('apps.testcases.sync._token', return_value='') as token, patch(
        'apps.testcases.sync._load_files', return_value=('a' * 40, []),
    ):
        summary = sync_profile(profile, actor=owner)
    assert summary.files == 0
    token.assert_called_once_with(profile)

    with patch('apps.testcases.views.sync_testcase_profile.apply_async') as enqueue:
        with django_capture_on_commit_callbacks(execute=True):
            queued = owner_client.post(f'/api/testcases/sync-profiles/{profile.pk}/sync/')
    assert queued.status_code == 202, queued.data
    assert queued.data['status'] == 'queued'
    enqueue.assert_called_once()

    with patch('apps.testcases.sync._token') as token:
        with pytest.raises(TestCaseSyncError, match='写入权限已撤销'):
            sync_profile(profile, actor=outsider)
    token.assert_not_called()

    profile.branch = 'changed-outside-admin-flow'
    profile.save(update_fields=['branch', 'updated_at'])
    with patch('apps.testcases.sync._token') as token:
        with pytest.raises(TestCaseSyncError, match='管理员绑定'):
            sync_profile(profile, actor=owner)
    token.assert_not_called()


def test_admin_legacy_binding_update_rolls_back_config_and_metadata_together():
    from apps.testcases import views

    owner = User.objects.create_user(username='review-binding-rollback-owner')
    admin = User.objects.create_user(username='review-binding-rollback-admin', is_staff=True)
    project = Project.objects.create(name='Binding rollback project', owner=owner)
    profile = TestCaseSyncProfile.objects.create(
        project=project,
        name='Legacy rollback profile',
        provider='github',
        repository_url='https://github.com/acme/rollback-cases',
        token_env_ref='github',
        created_by=owner,
    )
    bind = views._bind_sync_profile_credentials

    def bind_then_fail(current, actor):
        bind(current, actor)
        raise ValueError('rollback binding write')

    with patch('apps.testcases.views._bind_sync_profile_credentials', side_effect=bind_then_fail):
        with pytest.raises(ValueError, match='rollback binding write'):
            make_client(admin).patch(
                f'/api/testcases/sync-profiles/{profile.pk}/', {'name': 'Must roll back'},
                format='json',
            )

    profile.refresh_from_db()
    assert profile.name == 'Legacy rollback profile'
    assert profile.credential_bound_by_id is None
    assert profile.credential_binding_fingerprint == ''


def test_same_source_hash_skips_local_write_and_revision():
    owner = User.objects.create_user(username='review-sync-hash-owner')
    project = Project.objects.create(name='Source hash project', owner=owner)
    profile = TestCaseSyncProfile.objects.create(
        project=project, name='Hash source', provider='github',
        repository_url='https://github.com/acme/hash-cases', created_by=owner,
    )
    body = b'id: same.case\ntitle: Remote title\nexpected_result: pass\n'
    testcase = TestCase.objects.create(
        project=project, author=owner, external_ref='same.case', title='Locally edited',
        expected_result='local result',
    )
    old_sync = testcase.updated_at
    binding = TestCaseSourceBinding.objects.create(
        testcase=testcase, profile=profile, external_ref='same.case',
        source_path='cases/same.yaml', source_commit='b' * 40,
        source_hash=sha256(body).hexdigest(), last_synced_at=old_sync,
    )

    with patch('apps.testcases.sync._load_files', return_value=('c' * 40, [('cases/same.yaml', 'blob', body)])), patch(
        'apps.testcases.sync.record_test_case_revision',
    ) as revision:
        summary = sync_profile(profile, actor=owner)

    testcase.refresh_from_db()
    binding.refresh_from_db()
    assert summary.skipped == 1
    assert summary.updated == 0
    assert summary.conflicts == 0
    assert testcase.title == 'Locally edited'
    assert testcase.expected_result == 'local result'
    assert testcase.updated_at == old_sync
    assert binding.source_hash == sha256(body).hexdigest()
    assert binding.source_commit == 'b' * 40
    revision.assert_not_called()


def test_remote_and_local_changes_still_conflict():
    from datetime import timedelta

    from django.utils import timezone

    owner = User.objects.create_user(username='review-sync-conflict-owner')
    project = Project.objects.create(name='Conflict project', owner=owner)
    profile = TestCaseSyncProfile.objects.create(
        project=project, name='Conflict source', provider='github',
        repository_url='https://github.com/acme/conflict-cases', created_by=owner,
    )
    old_body = b'id: conflict.case\ntitle: Original\nexpected_result: pass\n'
    new_body = b'id: conflict.case\ntitle: Remote changed\nexpected_result: pass\n'
    testcase = TestCase.objects.create(
        project=project, author=owner, external_ref='conflict.case', title='Local changed',
        expected_result='local result',
    )
    synced_at = timezone.now() - timedelta(days=2)
    TestCase.objects.filter(pk=testcase.pk).update(updated_at=synced_at + timedelta(days=1))
    TestCaseSourceBinding.objects.create(
        testcase=testcase, profile=profile, external_ref='conflict.case',
        source_path='cases/conflict.yaml', source_hash=sha256(old_body).hexdigest(),
        last_synced_at=synced_at,
    )

    with patch('apps.testcases.sync._load_files', return_value=('d' * 40, [('cases/conflict.yaml', 'blob', new_body)])):
        summary = sync_profile(profile, actor=owner)

    testcase.refresh_from_db()
    assert summary.conflicts == 1
    assert summary.updated == 0
    assert testcase.title == 'Local changed'
    assert testcase.expected_result == 'local result'


@override_settings(MIGRATION_MODULES={})
def test_credential_binding_migration_follows_0005_without_trusting_legacy_profiles():
    loader = MigrationLoader(None)
    migration = loader.get_migration('testcases', '0006_testcasesyncprofile_credential_binding')
    assert ('testcases', '0005_testcasesyncprofile_sync_status') in migration.dependencies

    state = loader.project_state([('testcases', '0006_testcasesyncprofile_credential_binding')])
    profile_model = state.apps.get_model('testcases', 'TestCaseSyncProfile')
    assert profile_model._meta.get_field('credential_bound_by').null is True
    fingerprint = profile_model._meta.get_field('credential_binding_fingerprint')
    assert fingerprint.blank is True
    assert fingerprint.default == ''


@pytest.mark.parametrize(
    ('revoked_field', 'initial_roles'),
    [
        ('is_active', {'is_staff': True}),
        ('is_staff', {'is_staff': True}),
        ('is_superuser', {'is_superuser': True}),
    ],
)
def test_sync_rechecks_active_actor_and_current_global_roles_after_remote_load(
    revoked_field, initial_roles,
):
    owner = User.objects.create_user(username=f'review-sync-owner-{revoked_field}')
    actor = User.objects.create_user(
        username=f'review-sync-admin-{revoked_field}', **initial_roles,
    )
    project = Project.objects.create(name=f'Sync revoke project {revoked_field}', owner=owner)
    task_id = f'review-sync-revoke-{revoked_field}'
    profile = TestCaseSyncProfile.objects.create(
        project=project,
        name=f'Remote revoke profile {revoked_field}',
        provider='github',
        repository_url='https://github.com/acme/revocation-cases',
        created_by=owner,
        sync_task_id=task_id,
        sync_status='queued',
    )
    body = b'id: late.case\ntitle: Must not persist\nexpected_result: pass\n'

    def revoke_during_fetch(*_args, **_kwargs):
        User.objects.filter(pk=actor.pk).update(**{revoked_field: False})
        return 'e' * 40, [('cases/late.yaml', 'blob', body)]

    with patch('apps.testcases.sync._load_files', side_effect=revoke_during_fetch) as load:
        with pytest.raises(TestCaseSyncError, match='项目写入权限已撤销'):
            sync_testcase_profile.apply(
                args=(profile.pk, actor.pk), task_id=task_id, throw=True,
            )

    load.assert_called_once()
    assert not TestCase.objects.filter(project=project).exists()
    profile.refresh_from_db()
    assert profile.sync_status == 'failed'
    assert profile.sync_error == '项目写入权限已撤销'
    assert profile.last_commit_sha == ''
    assert profile.last_sync_at is None


def test_sync_task_rechecks_actor_before_persisting_final_result():
    owner = User.objects.create_user(username='review-sync-final-owner')
    actor = User.objects.create_user(username='review-sync-final-admin', is_staff=True)
    project = Project.objects.create(name='Sync final result project', owner=owner)
    task_id = 'review-sync-final-result'
    profile = TestCaseSyncProfile.objects.create(
        project=project,
        name='Final result profile',
        provider='github',
        repository_url='https://github.com/acme/final-result-cases',
        created_by=owner,
        sync_task_id=task_id,
        sync_status='queued',
    )

    def revoke_before_result(current_profile, **_kwargs):
        User.objects.filter(pk=actor.pk).update(is_staff=False)
        return SyncSummary(
            profile_id=current_profile.pk,
            provider='github',
            commit='f' * 40,
            files=0,
            created=0,
            updated=0,
            skipped=0,
            conflicts=0,
            warnings=[],
        )

    with patch('apps.testcases.sync.sync_profile', side_effect=revoke_before_result):
        with pytest.raises(TestCaseSyncError, match='项目写入权限已撤销'):
            sync_testcase_profile.apply(
                args=(profile.pk, actor.pk), task_id=task_id, throw=True,
            )

    profile.refresh_from_db()
    assert profile.sync_status == 'failed'
    assert profile.sync_error == '项目写入权限已撤销'
    assert profile.sync_result == {}
    assert profile.last_commit_sha == ''
