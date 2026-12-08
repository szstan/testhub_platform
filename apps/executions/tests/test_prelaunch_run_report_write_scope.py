"""Read-only memberships must preserve execution and report history."""
import pytest
from django.urls import include, path
from rest_framework.test import APIClient

from apps.executions.models import TestPlan as Plan, TestRun as Run, TestRunCase as RunCase, TestRunCaseHistory as History
from apps.projects.models import Project, ProjectMember
from apps.reports.models import TestReport as Report
from apps.testcases.models import TestCase as Case
from apps.users.models import User

urlpatterns = [
    path('api/executions/', include('apps.executions.urls')),
    path('api/reports/', include('apps.reports.urls')),
]
pytestmark = pytest.mark.django_db


@pytest.fixture
def journey(settings):
    settings.ROOT_URLCONF = __name__
    owner = User.objects.create_user(username='prelaunch-owner')
    viewer = User.objects.create_user(username='prelaunch-viewer')
    writer = User.objects.create_user(username='prelaunch-writer')
    admin = User.objects.create_user(username='prelaunch-admin', is_staff=True)
    private_owner = User.objects.create_user(username='private-owner')
    project = Project.objects.create(name='Shared', owner=owner)
    target = Project.objects.create(name='Writer-owned target', owner=viewer)
    ProjectMember.objects.create(project=project, user=viewer, role='viewer')
    ProjectMember.objects.create(project=project, user=writer, role='tester')
    private = Project.objects.create(name='Private', owner=private_owner)
    plan = Plan.objects.create(name='Plan', creator=owner)
    plan.projects.add(project)
    run = Run.objects.create(name='Original run', project=project, test_plan=plan, assignee=writer, creator=owner)
    case = Case.objects.create(title='Case', project=project, author=owner)
    row = RunCase.objects.create(test_run=run, testcase=case, status='passed', actual_result='Preserved')
    history = History.objects.create(run_case=row, status='passed', executed_by=writer)
    report = Report.objects.create(name='Original report', project=project, execution=run, generated_by=owner, summary={'passed': 1})
    client = APIClient()
    return locals()


@pytest.mark.parametrize('method', ['patch', 'put', 'delete'])
def test_viewer_cannot_mutate_run_or_cascade_history(journey, method):
    data = journey
    data['client'].force_authenticate(data['viewer'])
    url = f"/api/executions/runs/{data['run'].pk}/"
    assert data['client'].get(url).status_code == 200
    payload = {'name': 'Tampered', 'status': 'completed', 'assignee': data['viewer'].pk}
    response = getattr(data['client'], method)(url, payload, format='json')
    assert response.status_code == 403, response.data
    data['run'].refresh_from_db()
    assert data['run'].name == 'Original run'
    assert data['run'].assignee_id == data['writer'].pk
    assert RunCase.objects.filter(pk=data['row'].pk).exists()
    assert History.objects.filter(pk=data['history'].pk).exists()


@pytest.mark.parametrize('role', ['owner', 'writer', 'admin'])
def test_project_writers_can_update_then_delete_run(journey, role):
    data = journey
    data['client'].force_authenticate(data[role])
    url = f"/api/executions/runs/{data['run'].pk}/"
    updated = data['client'].patch(url, {'name': 'Writable run'}, format='json')
    assert updated.status_code == 200, updated.data
    assert updated.data['name'] == 'Writable run'
    assert data['client'].delete(url).status_code == 204


@pytest.mark.parametrize('method', ['patch', 'put', 'delete'])
def test_viewer_cannot_mutate_report_or_move_it_to_owned_project(journey, method):
    data = journey
    data['client'].force_authenticate(data['viewer'])
    url = f"/api/reports/reports/{data['report'].pk}/"
    assert data['client'].get(url).status_code == 200
    payload = {'project': data['target'].pk, 'name': 'Tampered', 'execution': None, 'summary': {'passed': 999}}
    response = getattr(data['client'], method)(url, payload, format='json')
    assert response.status_code == 403, response.data
    data['report'].refresh_from_db()
    assert data['report'].name == 'Original report'
    assert data['report'].summary == {'passed': 1}
    assert data['report'].project_id == data['project'].pk
    assert data['report'].generated_by_id == data['owner'].pk


def test_report_creation_requires_write_and_project_transfer_requires_both_scopes(journey):
    data = journey
    client = data['client']
    client.force_authenticate(data['viewer'])
    response = client.post('/api/reports/reports/', {'project': data['project'].pk, 'name': 'Denied report'}, format='json')
    assert response.status_code == 403, response.data
    client.force_authenticate(data['writer'])
    url = f"/api/reports/reports/{data['report'].pk}/"
    response = client.patch(url, {'project': data['target'].pk, 'execution': None}, format='json')
    assert response.status_code == 403, response.data
    response = client.get(f"/api/reports/reports/?project={data['private'].pk}")
    assert response.status_code == 200


@pytest.mark.parametrize('role', ['owner', 'writer', 'admin'])
def test_project_writers_can_create_edit_and_delete_report(journey, role):
    data = journey
    client = data['client']
    client.force_authenticate(data[role])
    created = client.post('/api/reports/reports/', {'project': data['project'].pk, 'name': 'Writer report'}, format='json')
    assert created.status_code == 201, created.data
    assert created.data['generated_by'] == data[role].pk
    url = f"/api/reports/reports/{created.data['id']}/"
    updated = client.patch(url, {'summary': {'passed': 2}}, format='json')
    assert updated.status_code == 200, updated.data
    assert updated.data['summary'] == {'passed': 2}
    assert client.delete(url).status_code == 204
