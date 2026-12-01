"""A collectionless request remains private through scheduling and transport."""
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from rest_framework.test import APIClient

from apps.api_testing.models import (
    ApiCollection, ApiProject, ApiRequest, RequestHistory,
    ScheduledTask, TaskExecutionLog, TestSuite as ApiSuite,
)
from apps.api_testing.tasks import execute_scheduled_task
from apps.api_testing import utils
from apps.users.models import User

pytestmark = pytest.mark.django_db


@pytest.fixture
def graph():
    owner = User.objects.create_user(username='private-schedule-author')
    peer = User.objects.create_user(username='private-schedule-peer')
    staff = User.objects.create_user(username='private-schedule-staff', is_staff=True)
    superuser = User.objects.create_user(username='private-schedule-super', is_superuser=True)
    project = ApiProject.objects.create(name='Shared request project', owner=owner)
    project.members.add(peer)
    collection = ApiCollection.objects.create(name='Shared requests', project=project)
    private = ApiRequest.objects.create(
        name='Private definition', collection=None, created_by=owner,
        request_type='HTTP', method='GET', url='https://api.example.invalid/private',
    )
    shared = ApiRequest.objects.create(
        name='Shared definition', collection=collection, created_by=owner,
        request_type='HTTP', method='GET', url='https://api.example.invalid/shared',
    )
    return SimpleNamespace(**locals())


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def payload(definition):
    return {
        'name': 'Private request schedule', 'task_type': 'API_REQUEST',
        'trigger_type': 'INTERVAL', 'interval_seconds': 60, 'api_request': definition.pk,
    }


def stored_task(actor, definition):
    return ScheduledTask.objects.create(
        **{key: value for key, value in payload(definition).items() if key != 'api_request'},
        api_request=definition, created_by=actor, notify_on_success=False, notify_on_failure=False,
    )


@contextmanager
def mocked_transport():
    response = SimpleNamespace(status_code=200, headers={'content-type': 'application/json'}, text='{}')
    accept = Mock()
    with patch('apps.api_testing.utils.validate_outbound_url', side_effect=lambda url, **kwargs: url) as validate, patch(
        'apps.api_testing.utils.guarded_request', return_value=response,
    ) as transport, utils.request_acceptance_scope(accept):
        yield validate, transport, accept


@pytest.mark.parametrize('actor_name', ['peer', 'staff', 'superuser'])
def test_schedule_create_cannot_reference_another_authors_private_request(graph, actor_name):
    response = client_for(getattr(graph, actor_name)).post(
        '/api/api-testing/scheduled-tasks/', payload(graph.private), format='json',
    )
    assert response.status_code == 400, response.data
    assert 'api_request' in response.data
    assert ScheduledTask.objects.count() == 0


@pytest.mark.parametrize('actor_name', ['owner', 'staff', 'superuser'])
def test_author_can_schedule_and_edit_their_own_private_request(graph, actor_name):
    actor = getattr(graph, actor_name)
    definition = ApiRequest.objects.create(
        name='Actor-owned private', collection=None, created_by=actor,
        request_type='HTTP', method='GET', url='https://api.example.invalid/owned',
    )
    client = client_for(actor)
    created = client.post('/api/api-testing/scheduled-tasks/', payload(definition), format='json')
    assert created.status_code == 201, created.data
    edited = client.patch(
        f"/api/api-testing/scheduled-tasks/{created.data['id']}/", {'description': 'Still private'}, format='json',
    )
    assert edited.status_code == 200, edited.data
    assert ScheduledTask.objects.get(pk=created.data['id']).api_request_id == definition.pk


@pytest.mark.parametrize('replace_request', [False, True])
def test_partial_schedule_update_checks_the_effective_private_request(graph, replace_request):
    own = ApiRequest.objects.create(
        name='Peer private', collection=None, created_by=graph.peer,
        request_type='HTTP', method='GET', url='https://api.example.invalid/peer',
    )
    task = stored_task(graph.peer, own if replace_request else graph.private)
    previous_request = task.api_request_id
    changes = {'api_request': graph.private.pk} if replace_request else {'description': 'Cannot validate foreign definition'}
    response = client_for(graph.peer).patch(
        f'/api/api-testing/scheduled-tasks/{task.pk}/', changes, format='json',
    )
    assert response.status_code == 400, response.data
    task.refresh_from_db()
    assert task.api_request_id == previous_request
    assert task.description == ''


def test_unused_private_reference_cannot_leak_its_name_through_a_suite_schedule(graph):
    suite = ApiSuite.objects.create(name='Shared suite', project=graph.project, created_by=graph.owner)
    changes = {**payload(graph.private), 'task_type': 'TEST_SUITE', 'test_suite': suite.pk}
    response = client_for(graph.peer).post('/api/api-testing/scheduled-tasks/', changes, format='json')
    assert response.status_code == 400, response.data
    assert 'api_request' in response.data
    assert ScheduledTask.objects.count() == 0


@pytest.mark.parametrize('request_actor', ['peer', 'staff'])
def test_run_now_rejects_foreign_private_definition_before_queue_or_log(graph, request_actor):
    task = stored_task(graph.peer, graph.private)
    with patch('apps.api_testing.tasks.execute_scheduled_task.delay') as enqueue:
        response = client_for(getattr(graph, request_actor)).post(
            f'/api/api-testing/scheduled-tasks/{task.pk}/run_now/', {}, format='json',
        )
    assert response.status_code == 403, response.data
    enqueue.assert_not_called()
    assert not TaskExecutionLog.objects.filter(task=task).exists()


@pytest.mark.parametrize('actor_name', ['peer', 'staff', 'superuser'])
def test_foreign_private_execution_stops_before_resolution_acceptance_and_transport(graph, actor_name):
    with mocked_transport() as (validate, transport, accept), patch(
        'apps.api_testing.utils._resolved_request', wraps=utils._resolved_request,
    ) as resolve:
        result = utils.execute_api_request(graph.private, None, getattr(graph, actor_name))
    assert result['success'] is False
    resolve.assert_not_called()
    validate.assert_not_called()
    accept.assert_not_called()
    transport.assert_not_called()
    assert not RequestHistory.objects.filter(request=graph.private).exists()


@pytest.mark.parametrize('actor_name', ['owner', 'peer', 'staff', 'superuser'])
def test_project_request_execution_preserves_existing_member_and_administrator_access(graph, actor_name):
    with mocked_transport() as (_validate, transport, accept):
        result = utils.execute_api_request(graph.shared, None, getattr(graph, actor_name))
    assert result['success'] is True, result
    transport.assert_called_once()
    accept.assert_called_once()


def test_private_author_execution_still_succeeds(graph):
    with mocked_transport() as (_validate, transport, accept):
        result = utils.execute_api_request(graph.private, None, graph.owner)
    assert result['success'] is True, result
    transport.assert_called_once()
    accept.assert_called_once()
    assert RequestHistory.objects.get(pk=result['history_id']).executed_by_id == graph.owner.pk


def test_private_ownership_is_loaded_from_database_instead_of_stale_request_object(graph):
    ApiRequest.objects.filter(pk=graph.private.pk).update(created_by=graph.peer)
    assert graph.private.created_by_id == graph.owner.pk
    with mocked_transport() as (_validate, transport, accept):
        result = utils.execute_api_request(graph.private, None, graph.owner)
    assert result['success'] is False
    accept.assert_not_called()
    transport.assert_not_called()
    with mocked_transport() as (_validate, transport, accept):
        allowed = utils.execute_api_request(graph.private, None, graph.peer)
    assert allowed['success'] is True, allowed
    accept.assert_called_once()
    transport.assert_called_once()


@pytest.mark.parametrize('change', ['owner', 'collection'])
def test_permission_or_scope_change_during_preparation_is_rechecked_before_acceptance(graph, change):
    definition = graph.private if change == 'owner' else graph.shared
    original = utils._resolved_request

    def resolve_then_change(*args, **kwargs):
        resolved = original(*args, **kwargs)
        if change == 'owner':
            ApiRequest.objects.filter(pk=definition.pk).update(created_by=graph.peer)
        else:
            ApiRequest.objects.filter(pk=definition.pk).update(collection=None)
        return resolved

    with mocked_transport() as (_validate, transport, accept), patch(
        'apps.api_testing.utils._resolved_request', side_effect=resolve_then_change,
    ):
        result = utils.execute_api_request(definition, None, graph.owner)
    assert result['success'] is False
    accept.assert_not_called()
    transport.assert_not_called()


def test_legacy_worker_rejects_foreign_private_request_without_accepting_any_request(graph):
    task = stored_task(graph.peer, graph.private)
    log = TaskExecutionLog.objects.create(task=task)
    with mocked_transport() as (validate, transport, _accept), patch(
        'apps.api_testing.views.ScheduledTaskViewSet._send_notification',
    ):
        result = execute_scheduled_task.run(task.pk, log.pk)
    log.refresh_from_db()
    assert result['success'] is False
    assert log.status == 'FAILED'
    assert log.request_acceptance_count == 0
    validate.assert_not_called()
    transport.assert_not_called()
    assert not RequestHistory.objects.filter(request=graph.private).exists()
