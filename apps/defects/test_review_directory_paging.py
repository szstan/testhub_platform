import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.projects.models import Project, ProjectMember
from apps.users.models import User


@pytest.mark.django_db
def test_assignee_directory_is_bounded_searchable_and_returns_scoped_selection():
    actor = User.objects.create_user(username='paging-owner')
    project = Project.objects.create(name='Paging project', owner=actor)
    selected = None
    remote_member = None
    for index in range(61):
        values = {'username': f'paging-member-{index:02d}'}
        if index == 48:
            values['first_name'] = 'RemoteQueryMatch'
        member = User.objects.create_user(**values)
        ProjectMember.objects.create(project=project, user=member, role='developer')
        if index == 48:
            remote_member = member
        if index == 52:
            selected = member

    inactive = User.objects.create_user(username='paging-inactive', is_active=False)
    ProjectMember.objects.create(project=project, user=inactive, role='developer')
    outsider = User.objects.create_user(username='paging-outsider')
    Project.objects.create(name='Hidden project', owner=outsider)

    client = APIClient()
    client.force_authenticate(actor)
    url = reverse('defects-assignees')

    page_two = client.get(url, {'page': 2, 'page_size': 5, 'project_id': project.pk})
    assert page_two.status_code == 200
    assert page_two.data['count'] == 62
    assert len(page_two.data['results']) == 5
    assert page_two.data['next']

    page_one_with_selection = client.get(url, {
        'page': 1,
        'page_size': 5,
        'project_id': project.pk,
        'selected_id': selected.pk,
    })
    assert page_one_with_selection.status_code == 200
    assert len(page_one_with_selection.data['results']) == 5
    assert selected.pk not in {row['id'] for row in page_one_with_selection.data['results']}
    assert page_one_with_selection.data['selected']['id'] == selected.pk

    remote = client.get(url, {'search': 'RemoteQueryMatch', 'project_id': project.pk})
    assert remote.status_code == 200
    assert remote.data['count'] == 1
    assert remote.data['results'][0]['id'] == remote_member.pk

    bounded = client.get(url, {'page_size': 1000, 'project_id': project.pk})
    assert bounded.status_code == 200
    assert len(bounded.data['results']) <= 50
    assert inactive.pk not in {row['id'] for row in bounded.data['results']}
    assert outsider.pk not in {row['id'] for row in bounded.data['results']}

    hidden_selection = client.get(url, {
        'project_id': project.pk,
        'selected_id': outsider.pk,
    })
    assert hidden_selection.status_code == 200
    assert hidden_selection.data['selected'] is None


@pytest.mark.django_db
def test_assignee_directory_project_filter_does_not_include_peers_from_another_readable_project():
    actor = User.objects.create_user(username='multi-project-owner')
    first_project = Project.objects.create(name='First project', owner=actor)
    second_owner = User.objects.create_user(username='second-project-owner')
    second_project = Project.objects.create(name='Second project', owner=second_owner)
    second_member = User.objects.create_user(username='second-project-member')
    ProjectMember.objects.create(project=second_project, user=actor, role='tester')
    ProjectMember.objects.create(project=second_project, user=second_member, role='developer')

    client = APIClient()
    client.force_authenticate(actor)
    response = client.get(reverse('defects-assignees'), {'project_id': first_project.pk})

    assert response.status_code == 200
    assert response.data['count'] == 1
    assert {row['id'] for row in response.data['results']} == {actor.pk}
