import pytest
from rest_framework.test import APIClient

from apps.projects.models import Project, ProjectMember
from apps.users.models import User

pytestmark = pytest.mark.django_db


def test_read_only_member_can_filter_reviewers_without_acquiring_assignment_rights(settings):
    settings.ROOT_URLCONF = 'apps.testcases.manual_launch_urls'
    owner = User.objects.create_user(username='roster-owner')
    writer = User.objects.create_user(username='roster-writer')
    viewer = User.objects.create_user(username='roster-viewer')
    project = Project.objects.create(name='Readable reviewer roster', owner=owner)
    ProjectMember.objects.create(project=project, user=writer, role='tester')
    ProjectMember.objects.create(project=project, user=viewer, role='viewer')
    client = APIClient()
    client.force_authenticate(viewer)
    result = client.get('/api/reviews/reviews/eligible-reviewers/', {'projects': str(project.pk)})
    assert result.status_code == 200, result.data
    assert {row['id'] for row in result.data} == {owner.pk, writer.pk}
    denied = client.post('/api/reviews/reviews/', {
        'title': 'Not allowed', 'projects': [project.pk], 'testcases': [], 'reviewers': [writer.pk],
    }, format='json')
    assert denied.status_code == 403


def test_reviewer_lookup_does_not_disclose_unreadable_project_members(settings):
    settings.ROOT_URLCONF = 'apps.testcases.manual_launch_urls'
    owner = User.objects.create_user(username='scoped-roster-owner')
    outsider = User.objects.create_user(username='scoped-roster-outsider')
    readable = Project.objects.create(name='Own roster', owner=owner)
    private = Project.objects.create(name='Private roster', owner=outsider)
    client = APIClient()
    client.force_authenticate(owner)
    denied = client.get('/api/reviews/reviews/eligible-reviewers/', {
        'projects': f'{readable.pk},{private.pk}',
    })
    assert denied.status_code == 403
    assert outsider.username not in str(denied.data)
    for invalid in ['0', '-1', '9' * 100, f'{readable.pk},{readable.pk}']:
        response = client.get('/api/reviews/reviews/eligible-reviewers/', {'projects': invalid})
        assert response.status_code == 400, response.data
