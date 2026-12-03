import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.defects.models import Defect
from apps.projects.models import Project, ProjectMember
from apps.users.models import User

pytestmark = pytest.mark.django_db


@pytest.fixture
def defect_graph():
    owner = User.objects.create_user(username='target-owner')
    tester = User.objects.create_user(username='target-tester')
    outsider = User.objects.create_user(username='target-outsider')
    project = Project.objects.create(name='Target project', owner=owner)
    ProjectMember.objects.create(project=project, user=tester, role='tester')
    defect = Defect.objects.create(title='Target defect', project=project, reporter=owner)
    client = APIClient()
    client.force_authenticate(tester)
    return client, owner, tester, outsider, project, defect


def test_direct_assign_cannot_grant_visibility_to_project_outsider(defect_graph):
    client, _owner, _tester, outsider, project, defect = defect_graph
    directory = client.get(reverse('defects-assignees'), {
        'project_id': project.pk, 'selected_id': outsider.pk,
    })
    assert directory.status_code == 200
    assert directory.data['selected'] is None

    assign = client.post(
        reverse('defects-assign', args=[defect.pk]),
        {'assignee_id': outsider.pk}, format='json',
    )
    assert assign.status_code in {400, 403}, assign.data
    outsider_client = APIClient()
    outsider_client.force_authenticate(outsider)
    assert outsider_client.get(reverse('defects-detail', args=[defect.pk])).status_code == 404


@pytest.mark.parametrize('field', ['assignee_id', 'verifier_id'])
def test_create_cannot_add_project_outsider_as_participant(defect_graph, field):
    client, _owner, _tester, outsider, project, _defect = defect_graph
    response = client.post(reverse('defects-list'), {
        'title': 'Target boundary defect', 'project_id': project.pk, 'module': 'core',
        'defect_type': 'functional', 'severity': 'major', 'priority': 'p2',
        'source': 'manual', field: outsider.pk,
    }, format='json')
    assert response.status_code in {400, 403}, response.data


def test_valid_project_member_can_be_assigned(defect_graph):
    client, owner, _tester, _outsider, project, defect = defect_graph
    response = client.post(
        reverse('defects-assign', args=[defect.pk]), {'assignee_id': owner.pk}, format='json',
    )
    assert response.status_code == 200, response.data
    defect.refresh_from_db()
    assert defect.assignee_id == owner.pk
