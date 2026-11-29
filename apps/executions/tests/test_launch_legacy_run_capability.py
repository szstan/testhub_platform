import pytest
from django.urls import include, path
from rest_framework.test import APIClient

from apps.executions.models import TestPlan, TestRun, TestRunCase
from apps.projects.models import Project, ProjectMember
from apps.testcases.models import TestCase
from apps.users.models import User

urlpatterns = [path('api/executions/', include('apps.executions.urls'))]
pytestmark = pytest.mark.django_db


def test_nested_run_capability_matches_legacy_case_mutation_permission(settings):
    settings.ROOT_URLCONF = __name__
    owner = User.objects.create_user(username='run-capability-owner')
    viewer = User.objects.create_user(username='run-capability-viewer')
    project = Project.objects.create(name='Run capability project', owner=owner)
    ProjectMember.objects.create(project=project, user=viewer, role='viewer')
    case = TestCase.objects.create(project=project, title='Writable result', author=owner)
    plan = TestPlan.objects.create(name='Run capability plan', creator=owner)
    plan.projects.add(project)
    run = TestRun.objects.create(test_plan=plan, project=project, name='Run', creator=owner, assignee=owner)
    row = TestRunCase.objects.create(test_run=run, testcase=case, actual_result='Original result')
    client = APIClient()
    for actor, expected in ((owner, True), (viewer, False)):
        client.force_authenticate(actor)
        response = client.get(f'/api/executions/plans/{plan.pk}/')
        assert response.status_code == 200, response.data
        nested = response.data['test_runs'][0]
        assert nested['project_id'] == project.pk
        assert nested['can_write'] is expected
        assert nested['run_cases'][0]['actual_result'] == 'Original result'
    denied = client.patch(f'/api/executions/run_cases/{row.pk}/update_status/', {
        'status': 'passed', 'actual_result': 'Forbidden overwrite',
    }, format='json')
    assert denied.status_code == 403
    row.refresh_from_db()
    assert row.actual_result == 'Original result'
