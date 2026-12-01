import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import include, path
from rest_framework.test import APIClient

from apps.executions.models import TestPlan
from apps.executions.serializers import TestPlanSerializer
from apps.executions.views import TestPlanViewSet
from apps.projects.models import Project, ProjectMember
from apps.users.models import User


pytestmark = pytest.mark.django_db
urlpatterns = [path('api/executions/', include('apps.executions.urls'))]


@pytest.fixture(autouse=True)
def isolated_urls(settings):
    settings.ROOT_URLCONF = __name__


@pytest.fixture
def plan_scope():
    owner = User.objects.create_user(username='plan-scope-owner', password='pass')
    peer = User.objects.create_user(username='plan-scope-peer', password='pass')
    viewer = User.objects.create_user(username='plan-scope-viewer', password='pass')
    outsider = User.objects.create_user(username='plan-scope-outsider', password='pass')
    inactive = User.objects.create_user(username='plan-scope-inactive', password='pass', is_active=False)
    first = Project.objects.create(name='Plan scope first', owner=owner)
    second = Project.objects.create(name='Plan scope second', owner=owner)
    for project in (first, second):
        ProjectMember.objects.create(project=project, user=peer, role='tester')
        ProjectMember.objects.create(project=project, user=viewer, role='viewer')
        ProjectMember.objects.create(project=project, user=inactive, role='tester')
    ProjectMember.objects.create(project=first, user=outsider, role='tester')
    client = APIClient()
    client.force_authenticate(user=owner)
    return {
        'client': client,
        'owner': owner,
        'peer': peer,
        'viewer': viewer,
        'outsider': outsider,
        'inactive': inactive,
        'first': first,
        'second': second,
    }


def test_create_and_detail_persist_selected_active_assignees_and_partial_update_preserves_them(plan_scope):
    data = plan_scope
    response = data['client'].post('/api/executions/plans/', {
        'name': 'Scoped plan',
        'projects': [data['first'].pk],
        'testcases': [],
        'assignees': [data['peer'].pk],
    }, format='json')

    assert response.status_code == 201, response.data
    plan = TestPlan.objects.get(pk=response.data['id'])
    assert list(plan.assignees.values_list('pk', flat=True)) == [data['peer'].pk]
    assert response.data['assignees'] == [data['peer'].pk]

    detail = data['client'].get(f'/api/executions/plans/{plan.pk}/')
    assert detail.status_code == 200, detail.data
    assert detail.data['assignees'] == [data['peer'].pk]

    preserved = data['client'].patch(
        f'/api/executions/plans/{plan.pk}/', {'name': 'Renamed plan'}, format='json',
    )
    assert preserved.status_code == 200, preserved.data
    plan.refresh_from_db()
    assert list(plan.assignees.values_list('pk', flat=True)) == [data['peer'].pk]

    # Existing project visibility semantics include viewer memberships.
    viewer_assignment = data['client'].patch(
        f'/api/executions/plans/{plan.pk}/',
        {'assignees': [data['viewer'].pk]}, format='json',
    )
    assert viewer_assignment.status_code == 200, viewer_assignment.data
    assert viewer_assignment.data['assignees'] == [data['viewer'].pk]


def test_create_and_update_reject_inactive_or_out_of_scope_assignees(plan_scope):
    data = plan_scope
    invalid_creates = [data['outsider'].pk, data['inactive'].pk]
    for assignee_id in invalid_creates:
        response = data['client'].post('/api/executions/plans/', {
            'name': f'Invalid assignment {assignee_id}',
            'projects': [data['first'].pk, data['second'].pk],
            'testcases': [],
            'assignees': [assignee_id],
        }, format='json')
        assert response.status_code == 400, response.data
        assert 'assignees' in response.data

    created = data['client'].post('/api/executions/plans/', {
        'name': 'Valid plan',
        'projects': [data['first'].pk, data['second'].pk],
        'testcases': [],
        'assignees': [data['peer'].pk],
    }, format='json')
    assert created.status_code == 201, created.data
    plan_id = created.data['id']

    invalid_update = data['client'].patch(
        f'/api/executions/plans/{plan_id}/',
        {'assignees': [data['outsider'].pk]}, format='json',
    )
    assert invalid_update.status_code == 400, invalid_update.data
    assert 'assignees' in invalid_update.data
    plan = TestPlan.objects.get(pk=plan_id)
    assert list(plan.assignees.values_list('pk', flat=True)) == [data['peer'].pk]

    outside_one_selected_project = User.objects.create_user(username='plan-scope-one-project-peer')
    ProjectMember.objects.create(project=data['first'], user=outside_one_selected_project, role='tester')
    invalid_partial_scope = data['client'].patch(
        f'/api/executions/plans/{plan_id}/',
        {'assignees': [outside_one_selected_project.pk]}, format='json',
    )
    assert invalid_partial_scope.status_code == 400, invalid_partial_scope.data
    assert 'assignees' in invalid_partial_scope.data

    single_project = data['client'].post('/api/executions/plans/', {
        'name': 'One-project assignment',
        'projects': [data['first'].pk],
        'testcases': [],
        'assignees': [outside_one_selected_project.pk],
    }, format='json')
    assert single_project.status_code == 201, single_project.data
    reassigned_projects = data['client'].patch(
        f"/api/executions/plans/{single_project.data['id']}/",
        {'projects': [data['first'].pk, data['second'].pk]}, format='json',
    )
    assert reassigned_projects.status_code == 400, reassigned_projects.data
    retained = TestPlan.objects.get(pk=single_project.data['id'])
    assert list(retained.projects.values_list('pk', flat=True)) == [data['first'].pk]
    assert list(retained.assignees.values_list('pk', flat=True)) == [outside_one_selected_project.pk]


def test_assignee_options_are_scoped_to_every_selected_project(plan_scope):
    data = plan_scope
    response = data['client'].get(
        '/api/executions/plans/eligible-assignees/',
        {'project_ids': [data['first'].pk, data['second'].pk]},
    )
    assert response.status_code == 200, response.data
    returned_ids = {row['id'] for row in response.data}
    assert returned_ids == {data['owner'].pk, data['peer'].pk, data['viewer'].pk}


def test_editor_must_have_write_access_to_all_selected_projects(plan_scope):
    data = plan_scope
    actor = User.objects.create_user(username='plan-scope-mixed-writer')
    ProjectMember.objects.create(project=data['first'], user=actor, role='tester')
    ProjectMember.objects.create(project=data['second'], user=actor, role='viewer')
    client = APIClient()
    client.force_authenticate(user=actor)

    response = client.post('/api/executions/plans/', {
        'name': 'Mixed write plan',
        'projects': [data['first'].pk, data['second'].pk],
        'testcases': [],
        'assignees': [data['peer'].pk],
    }, format='json')
    assert response.status_code == 403, response.data
    assert not TestPlan.objects.filter(name='Mixed write plan').exists()

    options = client.get(
        '/api/executions/plans/eligible-assignees/',
        {'project_ids': [data['first'].pk, data['second'].pk]},
    )
    assert options.status_code == 403, options.data


def test_plan_list_project_id_field_query_count_is_constant_with_prefetched_projects(plan_scope):
    data = plan_scope
    plan_ids = []
    for index in range(10):
        plan = TestPlan.objects.create(name=f'Query plan {index}', creator=data['owner'])
        plan.projects.add(data['first'])
        plan_ids.append(plan.pk)

    observed = []
    for count in (1, 10):
        plans = list(TestPlan.objects.filter(pk__in=plan_ids[:count]).prefetch_related('projects'))
        with CaptureQueriesContext(connection) as captured:
            serialized_ids = [TestPlanSerializer().get_project_ids(plan) for plan in plans]
        assert serialized_ids == [[data['first'].pk]] * count
        observed.append(len(captured))

    assert observed == [0, 0], observed
    assert 'projects' in TestPlanViewSet.queryset._prefetch_related_lookups
