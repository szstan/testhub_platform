from datetime import timedelta
from unittest.mock import patch

import pytest
from django.urls import include, path
from django.utils import timezone
from rest_framework.test import APIClient

from apps.executions.adapters import AdapterConflict, ApiExecutorAdapter
from apps.executions.models import ExecutionDataset, ExecutionFixture, ExecutionFixtureAudit, ExecutionJob
from apps.projects.models import Project, ProjectMember
from apps.users.models import User


urlpatterns = [path('api/executions/', include('apps.executions.urls'))]


@pytest.fixture(autouse=True)
def isolated_urls(settings):
    settings.ROOT_URLCONF = __name__


@pytest.fixture
def lifecycle_users(db):
    owner = User.objects.create_user(username='dataset-lifecycle-owner', password='pass')
    viewer = User.objects.create_user(username='dataset-lifecycle-viewer', password='pass')
    outsider = User.objects.create_user(username='dataset-lifecycle-outsider', password='pass')
    project = Project.objects.create(name='Dataset Lifecycle Project', owner=owner)
    other_project = Project.objects.create(name='Other Dataset Lifecycle Project', owner=outsider)
    ProjectMember.objects.create(project=project, user=viewer, role='viewer')
    return owner, viewer, outsider, project, other_project


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def job_payload(project, dataset):
    return {
        'project': project.pk,
        'dataset': dataset.pk,
        'source_type': 'api',
        'source_id': 'api:suite:lifecycle',
        'trigger': 'manual',
        'environment_snapshot': {},
        'priority': 'normal',
    }


@pytest.mark.django_db
def test_expired_dataset_blocks_new_use_but_preserves_existing_snapshot(lifecycle_users):
    owner, _viewer, _outsider, project, _other_project = lifecycle_users
    dataset = ExecutionDataset.objects.create(
        project=project,
        name='expires after creation',
        data=[{'account': 'existing'}],
        expires_at=timezone.now() + timedelta(hours=1),
        created_by=owner,
    )
    client = client_for(owner)
    payload = job_payload(project, dataset)
    created = client.post(
        '/api/executions/jobs/', payload, format='json',
        HTTP_IDEMPOTENCY_KEY='dataset-lifecycle-before-expiry',
    )
    assert created.status_code == 201, created.data
    job = ExecutionJob.objects.get(pk=created.data['id'])
    frozen_snapshot = job.dataset_snapshot
    frozen_variants = list(job.variants.order_by('ordinal').values_list('payload', flat=True))

    dataset.expires_at = timezone.now() - timedelta(seconds=1)
    dataset.save(update_fields=['expires_at'])
    replay = client.post(
        '/api/executions/jobs/', payload, format='json',
        HTTP_IDEMPOTENCY_KEY='dataset-lifecycle-before-expiry',
    )
    assert replay.status_code == 200, replay.data
    rejected = client.post(
        '/api/executions/jobs/', payload, format='json',
        HTTP_IDEMPOTENCY_KEY='dataset-lifecycle-after-expiry',
    )
    assert rejected.status_code == 400, rejected.data
    assert 'expired' in str(rejected.data).lower()

    dispatched = []
    ApiExecutorAdapter().submit(
        job,
        dispatcher=lambda _job, _attempt, variant: dispatched.append(variant.payload),
    )
    assert dispatched == frozen_variants
    job.refresh_from_db()
    assert job.dataset_snapshot == frozen_snapshot
    assert list(job.variants.order_by('ordinal').values_list('payload', flat=True)) == frozen_variants
    deletion = client.delete(f'/api/executions/datasets/{dataset.pk}/')
    assert deletion.status_code == 400, deletion.data
    job.refresh_from_db()
    assert job.dataset_id == dataset.pk


@pytest.mark.django_db
@pytest.mark.parametrize('kind', ['jobs', 'fixtures'])
def test_dataset_transfer_and_delete_reject_referenced_registration(lifecycle_users, kind):
    owner, _viewer, _outsider, project, other_project = lifecycle_users
    ProjectMember.objects.create(project=other_project, user=owner, role='tester')
    dataset = ExecutionDataset.objects.create(project=project, name=f'referenced {kind}', created_by=owner)
    client = client_for(owner)
    if kind == 'jobs':
        registered = client.post(
            '/api/executions/jobs/', job_payload(project, dataset), format='json',
            HTTP_IDEMPOTENCY_KEY=f'referenced-{kind}',
        )
    else:
        registered = client.post('/api/executions/fixtures/', {
            'project': project.pk,
            'dataset': dataset.pk,
            'run_id': f'referenced-{kind}',
            'references': {'users': ['safe-id']},
        }, format='json')
    assert registered.status_code == 201, registered.data

    transfer = client.patch(
        f'/api/executions/datasets/{dataset.pk}/', {'project': other_project.pk}, format='json',
    )
    deletion = client.delete(f'/api/executions/datasets/{dataset.pk}/')

    assert transfer.status_code == 400
    assert deletion.status_code == 400
    dataset.refresh_from_db()
    assert dataset.project_id == project.pk
    assert ExecutionDataset.objects.filter(pk=dataset.pk).exists()
    if kind == 'jobs':
        assert ExecutionJob.objects.filter(dataset=dataset).count() == 1
    else:
        assert ExecutionFixture.objects.filter(dataset=dataset).count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize('kind', ['jobs', 'fixtures'])
@pytest.mark.parametrize('change', ['move', 'disable', 'expire', 'delete', 'revoke'])
def test_registration_rechecks_dataset_scope_permission_and_validity_after_validation(
    lifecycle_users, kind, change,
):
    owner, _viewer, _outsider, project, other_project = lifecycle_users
    dataset = ExecutionDataset.objects.create(project=project, name=f'recheck {kind} {change}', created_by=owner)
    registrar = owner
    if change == 'move':
        ProjectMember.objects.create(project=other_project, user=owner, role='tester')
    elif change == 'revoke':
        registrar = User.objects.create_user(username=f'revoked-{kind}', password='pass')
        ProjectMember.objects.create(project=project, user=registrar, role='tester')
    client = client_for(registrar)
    changed = []
    real_select_for_update = ExecutionDataset.objects.select_for_update

    def interleave(*args, **kwargs):
        if not changed:
            changed.append(change)
            if change == 'move':
                ExecutionDataset.objects.filter(pk=dataset.pk).update(project_id=other_project.pk)
            elif change == 'disable':
                ExecutionDataset.objects.filter(pk=dataset.pk).update(enabled=False)
            elif change == 'expire':
                ExecutionDataset.objects.filter(pk=dataset.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
            elif change == 'delete':
                ExecutionDataset.objects.filter(pk=dataset.pk).delete()
            elif change == 'revoke':
                ProjectMember.objects.filter(project=project, user=registrar).delete()
        return real_select_for_update(*args, **kwargs)

    with patch.object(ExecutionDataset.objects, 'select_for_update', side_effect=interleave):
        if kind == 'jobs':
            response = client.post(
                '/api/executions/jobs/', job_payload(project, dataset), format='json',
                HTTP_IDEMPOTENCY_KEY=f'recheck-{kind}-{change}',
            )
        else:
            response = client.post('/api/executions/fixtures/', {
                'project': project.pk,
                'dataset': dataset.pk,
                'run_id': f'recheck-{kind}-{change}',
                'references': {'users': ['safe-id']},
            }, format='json')

    assert changed == [change]
    assert response.status_code == (403 if change == 'revoke' else 400), response.data
    assert not ExecutionJob.objects.filter(idempotency_key=f'recheck-{kind}-{change}').exists()
    assert not ExecutionFixture.objects.filter(run_id=f'recheck-{kind}-{change}').exists()


@pytest.mark.django_db
def test_adapter_rejects_unfrozen_expired_dataset_before_dispatch(lifecycle_users):
    owner, _viewer, _outsider, project, _other_project = lifecycle_users
    dataset = ExecutionDataset.objects.create(
        project=project,
        name='expired direct job dataset',
        data=[{'account': 'blocked'}],
        expires_at=timezone.now() - timedelta(seconds=1),
        created_by=owner,
    )
    job = ExecutionJob.objects.create(
        project=project,
        dataset=dataset,
        source_type='api',
        source_id='api:suite:expired',
        requested_by=owner,
    )
    dispatched = []
    with pytest.raises(AdapterConflict, match='expired'):
        ApiExecutorAdapter().submit(
            job,
            dispatcher=lambda *_args: dispatched.append('called'),
        )
    assert dispatched == []
    assert job.variants.count() == 0


@pytest.mark.django_db
def test_fixture_registration_confirmation_is_explicit_redacted_and_idempotent(lifecycle_users):
    owner, viewer, outsider, project, other_project = lifecycle_users
    dataset = ExecutionDataset.objects.create(
        project=project,
        name='fixture dataset',
        data=[{'password': 'must-not-leak', 'account': 'safe-id'}],
        secret_refs=['TESTHUB_FIXTURE_SECRET'],
        created_by=owner,
    )
    client = client_for(owner)
    dataset_response = client.get('/api/executions/datasets/')
    assert dataset_response.status_code == 200
    dataset_payload = dataset_response.data['results'][0]
    assert dataset_payload['data'][0]['password'] == '[REDACTED]'
    assert 'secret_refs' not in dataset_payload

    payload = {
        'project': project.pk,
        'dataset': dataset.pk,
        'run_id': 'fixture-run-101',
        'references': {'users': ['user-101', 'user-102']},
    }
    prepared = client.post('/api/executions/fixtures/', payload, format='json')
    assert prepared.status_code == 201, prepared.data
    fixture_id = prepared.data['id']
    assert prepared.data['references'] == payload['references']
    assert prepared.data['cleanup_required'] is True
    assert ExecutionFixtureAudit.objects.filter(fixture_id=fixture_id, action='prepared').count() == 1

    repeated = client.post('/api/executions/fixtures/', payload, format='json')
    assert repeated.status_code == 200, repeated.data
    assert repeated.data['id'] == fixture_id
    assert ExecutionFixtureAudit.objects.filter(fixture_id=fixture_id, action='prepared').count() == 1

    dataset.expires_at = timezone.now() - timedelta(seconds=1)
    dataset.save(update_fields=['expires_at'])
    repeated_after_expiry = client.post('/api/executions/fixtures/', payload, format='json')
    assert repeated_after_expiry.status_code == 200, repeated_after_expiry.data
    expired_new_use = client.post(
        '/api/executions/fixtures/', {**payload, 'run_id': 'fixture-run-after-expiry'}, format='json',
    )
    assert expired_new_use.status_code == 400, expired_new_use.data

    conflict = client.post(
        '/api/executions/fixtures/', {**payload, 'references': {'users': ['user-999']}}, format='json',
    )
    assert conflict.status_code == 409, conflict.data
    mismatch = client.post(
        f'/api/executions/fixtures/{fixture_id}/cleanup/',
        {'confirmed': True, 'references': {'users': ['user-101']}},
        format='json',
    )
    assert mismatch.status_code == 409, mismatch.data
    assert not ExecutionFixtureAudit.objects.filter(fixture_id=fixture_id, action='cleanup_confirmed').exists()

    no_handler = client.post(f'/api/executions/fixtures/{fixture_id}/cleanup/', {}, format='json')
    assert no_handler.status_code == 200
    assert no_handler.data['status'] == 'skipped'
    assert no_handler.data['external_action_performed'] is False
    fixture = ExecutionFixture.objects.get(pk=fixture_id)
    assert fixture.cleanup_required is True

    confirmed = client.post(
        f'/api/executions/fixtures/{fixture_id}/cleanup/',
        {'confirmed': True, 'references': prepared.data['references'], 'note': 'Removed by operator'},
        format='json',
    )
    assert confirmed.status_code == 200, confirmed.data
    assert confirmed.data['status'] == 'confirmed'
    assert confirmed.data['external_action_performed'] is False
    assert ExecutionFixture.objects.get(pk=fixture_id).cleanup_required is False

    duplicate_confirmation = client.post(
        f'/api/executions/fixtures/{fixture_id}/cleanup/',
        {'confirmed': True, 'references': prepared.data['references']},
        format='json',
    )
    assert duplicate_confirmation.status_code == 200
    assert duplicate_confirmation.data['already_confirmed'] is True
    audits = client.get('/api/executions/fixture-audits/', {'fixture': fixture_id})
    assert audits.status_code == 200
    assert [item['action'] for item in audits.data['results']] == ['cleanup_confirmed', 'prepared']
    assert all(item['external_action_performed'] is False for item in audits.data['results'])

    viewer_client = client_for(viewer)
    denied = viewer_client.post('/api/executions/fixtures/', payload, format='json')
    assert denied.status_code == 403, denied.data
    denied_confirmation = viewer_client.post(
        f'/api/executions/fixtures/{fixture_id}/cleanup/',
        {'confirmed': True, 'references': prepared.data['references']},
        format='json',
    )
    assert denied_confirmation.status_code == 403, denied_confirmation.data

    outsider_client = client_for(outsider)
    isolated = outsider_client.get(f'/api/executions/fixtures/{fixture_id}/')
    assert isolated.status_code == 404
    cross_project = client.post(
        '/api/executions/fixtures/',
        {
            'project': project.pk,
            'dataset': ExecutionDataset.objects.create(project=other_project, name='other').pk,
            'run_id': 'cross-project-fixture',
            'references': {'users': ['foreign-user']},
        },
        format='json',
    )
    assert cross_project.status_code == 400, cross_project.data


@pytest.mark.django_db
def test_fixture_rejects_wildcard_or_duplicate_object_ids(lifecycle_users):
    owner, _viewer, _outsider, project, _other_project = lifecycle_users
    client = client_for(owner)
    base = {'project': project.pk, 'run_id': 'invalid-reference-fixture'}
    wildcard = client.post(
        '/api/executions/fixtures/', {**base, 'references': {'users': ['*']}}, format='json',
    )
    duplicate = client.post(
        '/api/executions/fixtures/', {**base, 'references': {'users': ['u-1', 'u-1']}}, format='json',
    )
    assert wildcard.status_code == 400, wildcard.data
    assert duplicate.status_code == 400, duplicate.data
    assert not ExecutionFixture.objects.filter(project=project).exists()

    empty = client.post(
        '/api/executions/fixtures/',
        {**base, 'run_id': 'empty-reference-fixture', 'references': {'users': []}},
        format='json',
    )
    assert empty.status_code == 201, empty.data
    assert empty.data['references'] == {}
    assert empty.data['cleanup_required'] is False
