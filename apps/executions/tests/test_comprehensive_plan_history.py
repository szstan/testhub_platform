from datetime import timedelta

import pytest
from django.urls import include, path
from rest_framework.test import APIClient

from apps.executions.models import TestPlan as Plan, TestRun as Run, TestRunCase as RunCase, TestRunCaseHistory as History
from apps.projects.models import Project
from apps.testcases.models import TestCase as Case
from apps.users.models import User

urlpatterns = [path('api/executions/', include('apps.executions.urls'))]
pytestmark = pytest.mark.django_db


@pytest.fixture
def context(settings):
    settings.ROOT_URLCONF = __name__
    owner = User.objects.create_user(username='comprehensive-plan-owner')
    project = Project.objects.create(name='Comprehensive audited project', owner=owner)
    case = Case.objects.create(title='Audited case', project=project, author=owner)
    plan = Plan.objects.create(name='Audited plan', description='Original description', creator=owner)
    plan.projects.add(project)
    run = Run.objects.create(name='Audited run', project=project, test_plan=plan, assignee=owner, creator=owner)
    row = RunCase.objects.create(test_run=run, testcase=case)
    client = APIClient()
    client.force_authenticate(owner)
    return locals()


@pytest.mark.parametrize('change', [{'testcases': []}, {'projects': [], 'testcases': []}])
def test_plan_edit_cannot_cascade_delete_saved_results_and_their_history(context, change):
    data = context
    saved = data['client'].patch(f"/api/executions/run_cases/{data['row'].pk}/", {
        'status': 'passed', 'actual_result': 'Original evidence', 'comments': 'Original notes', 'elapsed_time': '00:00:03',
    }, format='json')
    assert saved.status_code == 200, saved.data
    snapshot = History.objects.get(run_case=data['row'])
    response = data['client'].patch(f"/api/executions/plans/{data['plan'].pk}/", {
        **change, 'description': 'Must roll back',
    }, format='json')
    assert response.status_code == 400, response.data
    data['plan'].refresh_from_db()
    data['row'].refresh_from_db()
    snapshot.refresh_from_db()
    assert data['plan'].description == 'Original description'
    assert data['plan'].projects.filter(pk=data['project'].pk).exists()
    assert data['row'].actual_result == snapshot.actual_result == 'Original evidence'
    assert snapshot.comments == 'Original notes'
    assert snapshot.elapsed_time == timedelta(seconds=3)
    assert snapshot.executed_by_id == data['owner'].pk


@pytest.mark.parametrize('fields', [
    {'status': 'passed'}, {'actual_result': 'Legacy observation'}, {'comments': 'Legacy note'},
    {'defects': [1]}, {'elapsed_time': timedelta(0)},
])
def test_legacy_result_without_a_history_row_is_also_preserved(context, fields):
    data = context
    for key, value in fields.items():
        setattr(data['row'], key, value)
    data['row'].save()
    response = data['client'].patch(f"/api/executions/plans/{data['plan'].pk}/", {'testcases': []}, format='json')
    assert response.status_code == 400, response.data
    assert RunCase.objects.filter(pk=data['row'].pk).exists()


def test_plan_metadata_still_updates_and_unexecuted_cases_can_be_removed(context):
    data = context
    extra = Case.objects.create(project=data['project'], author=data['owner'], title='Unexecuted case')
    extra_row = RunCase.objects.create(test_run=data['run'], testcase=extra)
    data['client'].patch(f"/api/executions/run_cases/{data['row'].pk}/", {'status': 'failed'}, format='json')
    response = data['client'].patch(f"/api/executions/plans/{data['plan'].pk}/", {
        'description': 'Writable metadata', 'testcases': [data['case'].pk],
    }, format='json')
    assert response.status_code == 200, response.data
    data['plan'].refresh_from_db()
    assert data['plan'].description == 'Writable metadata'
    assert not RunCase.objects.filter(pk=extra_row.pk).exists()
    assert History.objects.filter(run_case=data['row']).count() == 1
