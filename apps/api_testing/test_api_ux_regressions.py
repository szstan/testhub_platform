from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model

from apps.api_testing.models import (
    ApiCollection,
    ApiProject,
    ApiRequest,
    ScheduledTask,
    TaskExecutionLog,
)
from apps.api_testing.serializers import ScheduledTaskSerializer
from apps.api_testing.tasks import execute_scheduled_task

pytestmark = pytest.mark.django_db


@pytest.fixture
def api_ux_requests():
    user = get_user_model().objects.create_user(username='api-ux-scheduled-owner')
    http_project = ApiProject.objects.create(
        name='HTTP project', project_type='HTTP', status='IN_PROGRESS', owner=user,
    )
    websocket_project = ApiProject.objects.create(
        name='WebSocket project', project_type='WEBSOCKET', status='IN_PROGRESS', owner=user,
    )
    http_collection = ApiCollection.objects.create(name='HTTP requests', project=http_project)
    websocket_collection = ApiCollection.objects.create(name='WebSocket requests', project=websocket_project)
    http_request = ApiRequest.objects.create(
        collection=http_collection, name='HTTP request', method='GET',
        url='https://api.example.invalid/items', request_type='HTTP', created_by=user,
    )
    websocket_request = ApiRequest.objects.create(
        collection=websocket_collection, name='WebSocket request', method='GET',
        url='wss://api.example.invalid/socket', request_type='WEBSOCKET', created_by=user,
    )
    return SimpleNamespace(user=user, http_request=http_request, websocket_request=websocket_request)


def schedule_data(request_id):
    return {
        'name': 'HTTP scheduled request',
        'task_type': 'API_REQUEST',
        'trigger_type': 'INTERVAL',
        'interval_seconds': 60,
        'api_request': request_id,
    }


def test_scheduled_task_serializer_rejects_websocket_request(api_ux_requests):
    serializer = ScheduledTaskSerializer(
        data=schedule_data(api_ux_requests.websocket_request.pk),
        context={'request': SimpleNamespace(user=api_ux_requests.user)},
    )

    assert serializer.is_valid() is False
    assert 'api_request' in serializer.errors


def test_partial_scheduled_task_update_validates_effective_type_and_existing_request(api_ux_requests):
    task = ScheduledTask.objects.create(
        name='Legacy websocket schedule', task_type='API_REQUEST', trigger_type='INTERVAL',
        interval_seconds=60, api_request=api_ux_requests.websocket_request,
        created_by=api_ux_requests.user,
    )
    serializer = ScheduledTaskSerializer(
        task,
        data={'description': 'Keep the request HTTP-only'},
        partial=True,
        context={'request': SimpleNamespace(user=api_ux_requests.user)},
    )

    assert serializer.is_valid() is False
    assert 'api_request' in serializer.errors


def test_http_scheduled_request_is_valid_and_legacy_worker_fails_closed_for_websocket(api_ux_requests):
    valid = ScheduledTaskSerializer(
        data=schedule_data(api_ux_requests.http_request.pk),
        context={'request': SimpleNamespace(user=api_ux_requests.user)},
    )
    assert valid.is_valid(), valid.errors

    task = ScheduledTask.objects.create(
        name='Legacy websocket schedule', task_type='API_REQUEST', trigger_type='INTERVAL',
        interval_seconds=60, api_request=api_ux_requests.websocket_request,
        created_by=api_ux_requests.user,
    )
    log = TaskExecutionLog.objects.create(task=task)
    response = SimpleNamespace(status_code=200, headers={'content-type': 'application/json'}, text='{}')
    with patch('apps.api_testing.utils.validate_outbound_url', side_effect=lambda url, **kwargs: url) as validate, patch(
        'apps.api_testing.utils.guarded_request', return_value=response,
    ) as transport:
        result = execute_scheduled_task.run(task.pk, log.pk)

    log.refresh_from_db()
    assert result['success'] is False
    assert log.status == 'FAILED'
    assert 'HTTP' in log.error_message
    validate.assert_not_called()
    transport.assert_not_called()
