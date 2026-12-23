"""The HTTP stop mode must agree with the verified process control call."""
from unittest.mock import patch

import pytest
from rest_framework.test import APIClient

from apps.perf_testing.models import PerfExecution, PerfProject, PerfScenario


@pytest.fixture
def stop_endpoint(db, django_user_model):
    user = django_user_model.objects.create_user(username='stop-owner')
    project = PerfProject.objects.create(name='owned', owner=user)
    scenario = PerfScenario.objects.create(name='trial', project=project, created_by=user)
    execution = PerfExecution.objects.create(
        project=project, scenario=scenario, execution_no='stop-test', status='RUNNING', executed_by=user,
    )
    client = APIClient()
    client.force_authenticate(user=user)
    return client, f'/api/perf-testing/executions/{execution.pk}/stop/', execution


@pytest.mark.parametrize('fmt,data,expected', [
    ('json', {}, True), ('multipart', {}, True), ('json', {'graceful': False}, False),
    ('json', {'graceful': 'false'}, False), ('multipart', {'graceful': 'false'}, False),
    ('multipart', {'graceful': 'true'}, True),
])
def test_stop_mode_round_trip(stop_endpoint, fmt, data, expected):
    client, url, execution = stop_endpoint
    with patch('apps.perf_testing.views.executor.stop_execution', return_value=(True, 'ok')) as stop:
        response = client.post(url, data, format=fmt)
    assert response.status_code == 200
    assert response.data == {'success': True, 'message': 'ok'}
    stop.assert_called_once_with(execution, graceful=expected)


@pytest.mark.parametrize('data', [{'graceful': None}, {'graceful': 'maybe'}, {'graceful': []}, []])
def test_invalid_stop_body_sends_no_signal(stop_endpoint, data):
    client, url, _ = stop_endpoint
    with patch('apps.perf_testing.views.executor.stop_execution') as stop:
        response = client.post(url, data, format='json')
    assert response.status_code == 400
    stop.assert_not_called()
