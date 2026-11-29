from datetime import datetime

import pytest
from django.utils import timezone
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.api_testing.models import ApiCollection, ApiProject, ApiRequest, NotificationLog, RequestHistory, ScheduledTask
from apps.api_testing.views import NotificationLogViewSet, RequestHistoryViewSet
from apps.users.models import User

pytestmark = pytest.mark.django_db


def request_for(user, project_name, *, protocol='HTTP'):
    project = ApiProject.objects.create(name=project_name, owner=user, project_type=protocol, status='IN_PROGRESS')
    collection = ApiCollection.objects.create(project=project, name='Requests')
    return ApiRequest.objects.create(collection=collection, created_by=user, name='Owned request', request_type=protocol, url='http://127.0.0.1/owned')


def invoke(viewset, action, user, data=None, *, method='post'):
    factory = APIRequestFactory()
    request = getattr(factory, method)('/isolated-view-test/', data or {}, format='json')
    force_authenticate(request, user)
    return viewset.as_view({method: action})(request)


def test_clear_history_is_bounded_protocol_specific_and_actor_scoped():
    owner = User.objects.create_user(username='history-clear-owner')
    other = User.objects.create_user(username='history-clear-other')
    http = request_for(owner, 'Own HTTP')
    websocket = request_for(owner, 'Own WebSocket', protocol='WEBSOCKET')
    private = request_for(other, 'Private HTTP')
    RequestHistory.objects.bulk_create([
        RequestHistory(request=http, executed_by=owner, request_data={}) for _ in range(501)
    ])
    own_websocket = RequestHistory.objects.create(request=websocket, executed_by=owner, request_data={})
    foreign = RequestHistory.objects.create(request=private, executed_by=other, request_data={})

    response = invoke(RequestHistoryViewSet, 'clear', owner, {'request_type': 'HTTP'})
    assert response.status_code == 200, response.data
    assert response.data == {'scope': 'HTTP', 'deleted_count': 500, 'remaining_count': 1, 'batch_size': 500}
    assert RequestHistory.objects.filter(pk=own_websocket.pk).exists()
    assert RequestHistory.objects.filter(pk=foreign.pk).exists()
    assert RequestHistory.objects.filter(request=http).count() == 1
    again = invoke(RequestHistoryViewSet, 'clear', owner, {'request_type': 'HTTP'})
    assert again.data['deleted_count'] == 1
    assert again.data['remaining_count'] == 0
    assert invoke(RequestHistoryViewSet, 'clear', owner, {'request_type': 'ALL'}).status_code == 400
    assert RequestHistory.objects.filter(pk=foreign.pk).exists()


def test_notification_search_and_date_filters_keep_project_acl_and_validate_calendar_dates():
    owner = User.objects.create_user(username='notification-filter-owner')
    other = User.objects.create_user(username='notification-filter-other')
    request = request_for(owner, 'Notification project')
    private = request_for(other, 'Private notifications')
    own_task = ScheduledTask.objects.create(name='Own scheduled task', created_by=owner, api_request=request, task_type='API_REQUEST', trigger_type='INTERVAL', interval_seconds=60)
    private_task = ScheduledTask.objects.create(name='Private scheduled task', created_by=other, api_request=private, task_type='API_REQUEST', trigger_type='INTERVAL', interval_seconds=60)

    def log(task, name, day):
        row = NotificationLog.objects.create(task=task, task_name=name, notification_type='task_execution', sender_name='Fixture', sender_email='fixture@example.invalid', recipient_info=[], notification_content='Fixture only', status='success')
        NotificationLog.objects.filter(pk=row.pk).update(created_at=timezone.make_aware(datetime(2026, 11, day, 12, 0)))
        return row

    expected = log(own_task, 'Nightly selected', 20)
    log(own_task, 'Nightly old', 19)
    log(own_task, 'Other selected', 20)
    log(private_task, 'Nightly private', 20)
    response = invoke(NotificationLogViewSet, 'list', owner, {'search': 'Nightly', 'start_date': '2026-11-20', 'end_date': '2026-11-20'}, method='get')
    assert response.status_code == 200, response.data
    rows = response.data.get('results', response.data) if isinstance(response.data, dict) else response.data
    assert [row['id'] for row in rows] == [expected.pk]
    for params in [
        {'start_date': '2026-02-30'}, {'end_date': 'not-a-date'},
        {'start_date': '2026-11-21', 'end_date': '2026-11-20'},
    ]:
        invalid = invoke(NotificationLogViewSet, 'list', owner, params, method='get')
        assert invalid.status_code == 400, invalid.data
