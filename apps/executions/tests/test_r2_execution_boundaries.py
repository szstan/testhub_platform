import pytest
from django.urls import include, path
from rest_framework.test import APIClient
from unittest.mock import patch

from apps.api_testing.models import ApiCollection, ApiProject, ApiRequest
from apps.executions.adapters import ApiExecutorAdapter
from apps.executions.failure_intelligence import analyze_job_failures
from apps.executions.models import (
    ExecutionAttempt,
    ExecutionEvent,
    ExecutionFailureReview,
    ExecutionJob,
    ExecutionNotificationEvent,
    ExecutionNotificationSubscription,
    ExecutionQualityGateEvaluation,
    ExecutionSourceBinding,
)
from apps.executions.result_import import import_results
from apps.executions.source_contract import (
    SourceBindingError,
    parse_source_id,
    resolve_native_source,
    resolve_source_binding,
)
from apps.executions.source_workers import execute_api_source
from apps.monitor.models import NotificationChannel
from apps.projects.models import Project, ProjectMember
from apps.users.models import User


urlpatterns = [path('api/executions/', include('apps.executions.urls'))]
pytestmark = pytest.mark.django_db


def _client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _native_api_request(owner, *, request_type='HTTP'):
    project = ApiProject.objects.create(
        name=f'{request_type} source project',
        owner=owner,
        project_type='HTTP',
        status='IN_PROGRESS',
    )
    collection = ApiCollection.objects.create(project=project, name='Source collection')
    request = ApiRequest.objects.create(
        collection=collection,
        name=f'{request_type} source',
        request_type=request_type,
        url='https://example.test',
        created_by=owner,
    )
    return project, request


def test_project_viewer_can_read_jobs_and_bindings_but_cannot_mutate_or_dispatch(settings):
    settings.ROOT_URLCONF = __name__
    owner = User.objects.create_user(username='r2-execution-owner')
    viewer = User.objects.create_user(username='r2-execution-viewer')
    project = Project.objects.create(name='R2 execution project', owner=owner)
    ProjectMember.objects.create(project=project, user=viewer, role='viewer')
    native_project, native_request = _native_api_request(owner)
    native_project.members.add(viewer)
    source_id = f'api:request:{native_request.pk}'
    binding_create_request = ApiRequest.objects.create(
        collection=native_request.collection,
        name='Second HTTP source',
        url='https://example.test/second',
        created_by=owner,
    )
    binding_create_source_id = f'api:request:{binding_create_request.pk}'
    binding = ExecutionSourceBinding.objects.create(
        project=project,
        source_type='api',
        source_id=source_id,
        source_project_id=str(native_project.pk),
        created_by=owner,
    )

    dispatch_job = ExecutionJob.objects.create(
        project=project, source_type='api', source_id=source_id, requested_by=owner,
    )
    cancel_job = ExecutionJob.objects.create(
        project=project, source_type='api', source_id=source_id, requested_by=owner,
    )
    retry_job = ExecutionJob.objects.create(
        project=project, source_type='api', source_id=source_id, requested_by=owner,
    )
    retry_adapter = ApiExecutorAdapter(dispatcher=lambda *_: 'r2-retry-dispatch')
    first = retry_adapter.submit(retry_job)
    retry_adapter.collect_result(
        retry_job,
        retry_job.attempts.get(pk=first.attempt_id),
        {'status': 'failed', 'error_type': 'assertion'},
    )
    retry_adapter._schedule_retry_dispatch = lambda *_: None

    client = _client(viewer)
    owner_client = _client(owner)
    binding_read = client.get(f'/api/executions/source-bindings/{binding.pk}/')
    job_read = client.get(f'/api/executions/jobs/{dispatch_job.pk}/')
    binding_list = client.get('/api/executions/source-bindings/')
    job_list = client.get('/api/executions/jobs/')
    owner_binding_read = owner_client.get(f'/api/executions/source-bindings/{binding.pk}/')
    owner_job_read = owner_client.get(f'/api/executions/jobs/{dispatch_job.pk}/')
    binding_create = client.post(
        '/api/executions/source-bindings/',
        {
            'project': project.pk,
            'source_type': 'api',
            'source_id': binding_create_source_id,
            'source_project_id': str(native_project.pk),
            'metadata': {},
        },
        format='json',
    )
    binding_update = client.patch(
        f'/api/executions/source-bindings/{binding.pk}/',
        {'metadata': {'viewer_write_attempt': True}},
        format='json',
    )
    binding_disable = client.post(f'/api/executions/source-bindings/{binding.pk}/disable/')
    binding_delete = client.delete(f'/api/executions/source-bindings/{binding.pk}/')
    job_create = client.post(
        '/api/executions/jobs/',
        {'project': project.pk, 'source_type': 'api', 'source_id': source_id},
        format='json',
    )
    job_update = client.patch(f'/api/executions/jobs/{dispatch_job.pk}/', {'priority': 'high'}, format='json')
    job_delete = client.delete(f'/api/executions/jobs/{dispatch_job.pk}/')

    with patch('apps.executions.views.get_executor_adapter', return_value=ApiExecutorAdapter(
        dispatcher=lambda *_: 'r2-viewer-dispatch-attempt',
    )):
        job_dispatch = client.post(f'/api/executions/jobs/{dispatch_job.pk}/dispatch/', {}, format='json')
    with patch('apps.executions.views.get_executor_adapter', return_value=retry_adapter):
        job_retry = client.post(f'/api/executions/jobs/{retry_job.pk}/retry/', {}, format='json')
    job_cancel = client.post(f'/api/executions/jobs/{cancel_job.pk}/cancel/', {}, format='json')

    observed = {
        'binding_read': binding_read.status_code,
        'job_read': job_read.status_code,
        'binding_can_write': binding_read.data.get('can_write'),
        'job_can_write': job_read.data.get('can_write'),
        'binding_list_can_write': [row['can_write'] for row in binding_list.data['results']],
        'job_list_can_write': [row['can_write'] for row in job_list.data['results']],
        'owner_binding_can_write': owner_binding_read.data.get('can_write'),
        'owner_job_can_write': owner_job_read.data.get('can_write'),
        'binding_create': binding_create.status_code,
        'binding_update': binding_update.status_code,
        'binding_disable': binding_disable.status_code,
        'binding_delete': binding_delete.status_code,
        'job_create': job_create.status_code,
        'job_update': job_update.status_code,
        'job_delete': job_delete.status_code,
        'job_dispatch': job_dispatch.status_code,
        'job_retry': job_retry.status_code,
        'job_cancel': job_cancel.status_code,
    }
    assert observed == {
        'binding_read': 200,
        'job_read': 200,
        'binding_can_write': False,
        'job_can_write': False,
        'binding_list_can_write': [False],
        'job_list_can_write': [False, False, False],
        'owner_binding_can_write': True,
        'owner_job_can_write': True,
        'binding_create': 403,
        'binding_update': 403,
        'binding_disable': 403,
        'binding_delete': 405,
        'job_create': 403,
        'job_update': 405,
        'job_delete': 405,
        'job_dispatch': 403,
        'job_retry': 403,
        'job_cancel': 403,
    }


def test_viewer_cannot_write_failure_review_release_gate_or_events(settings):
    settings.ROOT_URLCONF = __name__
    owner = User.objects.create_user(username='r2-action-owner')
    viewer = User.objects.create_user(username='r2-action-viewer')
    project = Project.objects.create(name='R2 job action project', owner=owner)
    imported = import_results(
        project=project,
        payload=b'<testsuite><testcase name="checkout.login"><failure message="expected 200 actual 500"/></testcase></testsuite>',
        result_format='junit',
        external_run_id='r2-failure-review',
        requested_by=owner,
    )
    review_job = imported.job
    failure_cluster = analyze_job_failures(review_job)['clusters'][0]
    case_key = failure_cluster['cases'][0]
    signature = failure_cluster['signature']
    ProjectMember.objects.create(project=project, user=viewer, role='viewer')
    job = ExecutionJob.objects.create(project=project, source_type='api', requested_by=owner)
    baseline = ExecutionJob.objects.create(project=project, source_type='api', requested_by=owner)
    channel = NotificationChannel.objects.create(
        name='r2-action-gate-channel', type='EMAIL', config={}, created_by=owner,
    )
    ExecutionNotificationSubscription.objects.create(
        project=project, channel=channel, event_type='gate_failed', created_by=owner,
    )
    client = _client(viewer)
    owner_client = _client(owner)
    initial_gate_result = job.quality_gate_result

    review_response = client.post(
        f'/api/executions/jobs/{review_job.pk}/failure-review/',
        {'case_key': case_key, 'signature': signature, 'category': 'PRODUCT', 'note': 'viewer'},
        format='json',
    )
    suggestion_response = client.post(
        f'/api/executions/jobs/{review_job.pk}/failure-suggestions/',
        {'signature': signature},
        format='json',
    )
    gate_response = client.post(
        f'/api/executions/jobs/{job.pk}/release-gate/', {'policy_version': 'viewer-gate'}, format='json',
    )
    event_response = client.post(
        f'/api/executions/jobs/{job.pk}/events/',
        {'event_type': 'run_started', 'payload': {'attempt': 1}, 'idempotency_key': 'viewer-start'},
        format='json',
    )
    compare_response = client.post(
        f'/api/executions/jobs/{job.pk}/compare/', {'baseline_job_id': baseline.pk}, format='json',
    )
    job.refresh_from_db()
    observed = {
        'failure_review_status': review_response.status_code,
        'failure_suggestion_status': suggestion_response.status_code,
        'release_gate_status': gate_response.status_code,
        'event_status': event_response.status_code,
        'compare_status': compare_response.status_code,
        'failure_reviews': ExecutionFailureReview.objects.filter(job=review_job).count(),
        'release_evaluations': ExecutionQualityGateEvaluation.objects.filter(job=job, stage='release').count(),
        'notification_events': ExecutionNotificationEvent.objects.filter(project=project, event_type='gate_failed').count(),
        'result_events': ExecutionEvent.objects.filter(job=job).count(),
        'attempts': ExecutionAttempt.objects.filter(job=job).count(),
        'quality_gate_unchanged': job.quality_gate_result == initial_gate_result,
        'job_status': job.status,
    }
    assert observed == {
        'failure_review_status': 403,
        'failure_suggestion_status': 403,
        'release_gate_status': 403,
        'event_status': 403,
        'compare_status': 200,
        'failure_reviews': 0,
        'release_evaluations': 0,
        'notification_events': 0,
        'result_events': 0,
        'attempts': 0,
        'quality_gate_unchanged': True,
        'job_status': 'pending',
    }

    owner_review = owner_client.post(
        f'/api/executions/jobs/{review_job.pk}/failure-review/',
        {'case_key': case_key, 'signature': signature, 'category': 'PRODUCT', 'note': 'owner'},
        format='json',
    )
    assert owner_review.status_code == 201
    viewer_review_update = client.post(
        f'/api/executions/jobs/{review_job.pk}/failure-review/',
        {'case_key': case_key, 'signature': signature, 'category': 'TEST', 'note': 'viewer overwrite'},
        format='json',
    )
    assert viewer_review_update.status_code == 403
    stored_review = ExecutionFailureReview.objects.get(job=review_job)
    assert stored_review.category == 'PRODUCT'
    assert stored_review.note == 'owner'
    owner_review_update = owner_client.post(
        f'/api/executions/jobs/{review_job.pk}/failure-review/',
        {'case_key': case_key, 'signature': signature, 'category': 'TEST', 'note': 'owner update'},
        format='json',
    )
    assert owner_review_update.status_code == 200
    stored_review.refresh_from_db()
    assert stored_review.category == 'TEST'
    assert stored_review.note == 'owner update'
    owner_gate = owner_client.post(
        f'/api/executions/jobs/{job.pk}/release-gate/', {'policy_version': 'owner-gate'}, format='json',
    )
    assert owner_gate.status_code == 409
    assert ExecutionQualityGateEvaluation.objects.filter(job=job, stage='release').count() == 1
    assert ExecutionNotificationEvent.objects.filter(project=project, event_type='gate_failed').count() == 1
    owner_event = owner_client.post(
        f'/api/executions/jobs/{job.pk}/events/',
        {'event_type': 'run_started', 'payload': {'attempt': 1}, 'idempotency_key': 'owner-start'},
        format='json',
    )
    assert owner_event.status_code == 201
    assert ExecutionEvent.objects.filter(job=job).count() == 1
    assert ExecutionAttempt.objects.filter(job=job).count() == 1


def test_http_source_catalog_and_shared_resolution_reject_websocket_requests(settings):
    settings.ROOT_URLCONF = __name__
    owner = User.objects.create_user(username='r2-websocket-owner')
    project = Project.objects.create(name='R2 websocket execution project', owner=owner)
    native_project, http_request = _native_api_request(owner, request_type='HTTP')
    websocket = ApiRequest.objects.create(
        collection=http_request.collection,
        name='WebSocket source',
        request_type='WEBSOCKET',
        url='wss://example.test/socket',
        created_by=owner,
    )
    http_source_id = f'api:request:{http_request.pk}'
    websocket_source_id = f'api:request:{websocket.pk}'
    client = _client(owner)

    catalog = client.get('/api/executions/source-bindings/catalog/', {
        'source_type': 'api', 'source_project_id': native_project.pk,
    })
    exact_websocket = client.get('/api/executions/source-bindings/catalog/', {
        'source_type': 'api',
        'source_project_id': native_project.pk,
        'source_id': websocket_source_id,
    })
    binding_response = client.post(
        '/api/executions/source-bindings/',
        {
            'project': project.pk,
            'source_type': 'api',
            'source_id': websocket_source_id,
            'source_project_id': str(native_project.pk),
            'metadata': {},
        },
        format='json',
    )
    foreign_native_owner = User.objects.create_user(username='r2-foreign-native-owner')
    foreign_native_project, foreign_websocket = _native_api_request(
        foreign_native_owner, request_type='WEBSOCKET',
    )
    foreign_binding_response = client.post(
        '/api/executions/source-bindings/',
        {
            'project': project.pk,
            'source_type': 'api',
            'source_id': f'api:request:{foreign_websocket.pk}',
            'source_project_id': str(foreign_native_project.pk),
            'metadata': {},
        },
        format='json',
    )

    with pytest.raises(SourceBindingError, match='WebSocket'):
        resolve_native_source(parse_source_id('api', websocket_source_id), native_project.pk, owner)
    with pytest.raises(SourceBindingError, match='WebSocket'):
        resolve_source_binding(ExecutionJob(
            project=project, source_type='api', source_id=websocket_source_id,
        ))

    direct_binding = ExecutionSourceBinding.objects.create(
        project=project,
        source_type='api',
        source_id=websocket_source_id,
        source_project_id=str(native_project.pk),
        created_by=owner,
    )
    job = ExecutionJob.objects.create(
        project=project, source_type='api', source_id=websocket_source_id, requested_by=owner,
    )
    receipt = ApiExecutorAdapter(dispatcher=lambda *_: 'r2-websocket-dispatch').submit(job)
    attempt = job.attempts.get(pk=receipt.attempt_id)
    with patch('apps.executions.source_workers._api_execute', return_value=(True, {})) as execute_api:
        worker_result = execute_api_source.run(job.pk, attempt.pk)

    assert http_source_id in {item['id'] for item in catalog.data['sources']}
    assert websocket_source_id not in {item['id'] for item in catalog.data['sources']}
    assert exact_websocket.status_code == 404
    assert binding_response.status_code == 400
    assert 'source_id' in binding_response.data
    assert foreign_binding_response.status_code == 403
    assert direct_binding.pk is not None
    assert worker_result['status'] == 'failed'
    execute_api.assert_not_called()
