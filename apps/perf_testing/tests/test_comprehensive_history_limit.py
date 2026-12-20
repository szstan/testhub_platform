from datetime import timedelta

import pytest
from django.utils import timezone
from django.urls import include, path
from rest_framework.test import APIClient

from apps.perf_testing.models import PerfProject, PerfScenario, PerfExecution
from apps.users.models import User

urlpatterns = [path('api/perf-testing/', include('apps.perf_testing.urls'))]
pytestmark = pytest.mark.django_db


@pytest.fixture
def context(settings):
    settings.ROOT_URLCONF = __name__
    owner = User.objects.create_user(username='comprehensive-perf-owner')
    outsider = User.objects.create_user(username='comprehensive-perf-outsider')
    project = PerfProject.objects.create(name='Comprehensive performance metadata', owner=owner)
    scenario = PerfScenario.objects.create(name='No load execution', project=project, created_by=owner)
    executions = [PerfExecution.objects.create(scenario=scenario, project=project, execution_no=f'COMPREHENSIVE-LIMIT-{index}', status='COMPLETED', executed_by=owner, summary={'tps': index}) for index in range(3)]
    origin = timezone.now()
    for index, execution in enumerate(executions):
        PerfExecution.objects.filter(pk=execution.pk).update(created_at=origin + timedelta(seconds=index))
    client = APIClient()
    client.force_authenticate(owner)
    return locals()


@pytest.mark.parametrize('limit', ['abc', '-1', '0', '1.5', '9999999999999999999999999999999999999999'])
def test_bad_execution_history_limit_is_a_client_error(context, limit):
    response = context['client'].get(f"/api/perf-testing/scenarios/{context['scenario'].pk}/execution-history/", {'limit': limit})
    assert response.status_code == 400, response.data


@pytest.mark.parametrize('limit,expected', [(None, 3), ('1', 1), ('100', 3), ('101', 3)])
def test_positive_history_limit_is_bounded_and_keeps_chronological_order(context, limit, expected):
    params = {} if limit is None else {'limit': limit}
    response = context['client'].get(f"/api/perf-testing/scenarios/{context['scenario'].pk}/execution-history/", params)
    assert response.status_code == 200, response.data
    assert len(response.data) == expected
    assert [row['id'] for row in response.data] == sorted(row['id'] for row in response.data)


def test_limit_validation_does_not_widen_scenario_visibility(context):
    context['client'].force_authenticate(context['outsider'])
    response = context['client'].get(f"/api/perf-testing/scenarios/{context['scenario'].pk}/execution-history/", {'limit': 1})
    assert response.status_code == 404
