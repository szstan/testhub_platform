"""The defect directory must expose peers only through readable projects."""
import pytest
from django.urls import reverse
from rest_framework.test import APIClient
from apps.projects.models import Project, ProjectMember
from apps.users.models import User


@pytest.mark.django_db
def test_defect_assignee_directory_is_project_scoped_and_does_not_broaden_global_directory():
    owner = User.objects.create_user(username='directory-owner')
    writer = User.objects.create_user(username='directory-writer')
    outsider = User.objects.create_user(username='directory-outsider')
    inactive = User.objects.create_user(username='directory-inactive', is_active=False)
    project = Project.objects.create(name='Scoped', owner=owner)
    ProjectMember.objects.create(project=project, user=writer, role='developer')
    ProjectMember.objects.create(project=project, user=inactive, role='developer')
    Project.objects.create(name='Other', owner=outsider)
    client = APIClient()
    client.force_authenticate(owner)
    response = client.get(reverse('defects-assignees'))
    assert response.status_code == 200
    rows = response.data['results']
    assert response.data['count'] == 2
    assert {row['id'] for row in rows} == {owner.pk, writer.pk}
    directory = client.get('/api/users/')
    assert directory.status_code == 200
    rows = directory.data.get('results', []) if isinstance(directory.data, dict) else directory.data
    assert {row['id'] for row in rows} == {owner.pk}
    assert all(set(row).issubset({'id', 'username', 'first_name', 'last_name', 'email', 'avatar'}) for row in response.data['results'])
    client.force_authenticate(outsider)
    response = client.get(reverse('defects-assignees'))
    assert response.status_code == 200
    assert response.data['count'] == 1
    assert {row['id'] for row in response.data['results']} == {outsider.pk}
    client.force_authenticate(None)
    assert client.get(reverse('defects-assignees')).status_code in {401, 403}


@pytest.mark.django_db
def test_administrator_can_see_active_assignee_options_without_project_membership():
    admin = User.objects.create_user(username='directory-admin', is_staff=True)
    active = User.objects.create_user(username='directory-active')
    User.objects.create_user(username='directory-disabled', is_active=False)
    client = APIClient()
    client.force_authenticate(admin)
    response = client.get(reverse('defects-assignees'))
    assert response.status_code == 200
    assert response.data['count'] == 2
    assert {row['id'] for row in response.data['results']} == {admin.pk, active.pk}
