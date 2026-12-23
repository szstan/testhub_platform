"""The raw execution-project selector must carry explicit writable capabilities."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.projects.models import Project, ProjectMember
from apps.projects.views import get_all_projects
from apps.users.models import User

pytestmark = pytest.mark.django_db


def _options(user):
    # This endpoint intentionally returns one complete array even with page params.
    request = APIRequestFactory().get('/api/projects/all/', {'page': 2, 'page_size': 100})
    force_authenticate(request, user=user)
    return get_all_projects(request)


def test_raw_project_options_expose_current_writer_viewer_owner_and_staff_capabilities():
    actor = User.objects.create_user(username='r2-options-actor')
    owner = User.objects.create_user(username='r2-options-owner')
    owned = Project.objects.create(name='Owned', owner=actor)
    writable = Project.objects.create(name='Writable', owner=owner)
    readonly = Project.objects.create(name='Readonly', owner=owner)
    hidden = Project.objects.create(name='Hidden', owner=owner)
    ProjectMember.objects.create(project=writable, user=actor, role='tester')
    ProjectMember.objects.create(project=readonly, user=actor, role='viewer')

    response = _options(actor)
    assert response.status_code == 200
    assert isinstance(response.data, list)
    assert {row['id']: row.get('can_write') for row in response.data} == {
        owned.pk: True, writable.pk: True, readonly.pk: False,
    }
    assert all(set(row) == {'id', 'name', 'description', 'status', 'can_write'} for row in response.data)

    # Revocation must be reflected by the next request rather than a global cache.
    ProjectMember.objects.filter(project=writable, user=actor).update(role='viewer')
    changed = _options(actor)
    assert {row['id']: row['can_write'] for row in changed.data}[writable.pk] is False

    staff = User.objects.create_user(username='r2-options-staff', is_staff=True)
    staff_response = _options(staff)
    assert {row['id'] for row in staff_response.data} == {owned.pk, writable.pk, readonly.pk, hidden.pk}
    assert all(row['can_write'] is True for row in staff_response.data)


def test_raw_project_options_keep_201_rows_complete_with_bounded_acl_queries():
    owner = User.objects.create_user(username='r2-options-many-owner')
    actor = User.objects.create_user(username='r2-options-many-member')
    project_names = [f'R2 option project {index:03d}' for index in range(201)]
    Project.objects.bulk_create([Project(name=name, owner=owner) for name in project_names])
    projects = list(Project.objects.filter(owner=owner, name__in=project_names).order_by('name'))
    ProjectMember.objects.bulk_create([
        ProjectMember(project=project, user=actor, role='developer' if index % 2 else 'viewer')
        for index, project in enumerate(projects)
    ])
    with CaptureQueriesContext(connection) as queries:
        response = _options(actor)

    assert response.status_code == 200
    assert isinstance(response.data, list)
    assert len(response.data) == 201
    assert {row['id']: row.get('can_write') for row in response.data} == {
        project.pk: bool(index % 2) for index, project in enumerate(projects)
    }
    member_queries = [q['sql'] for q in queries if 'project_members' in q['sql'].lower()]
    assert len(member_queries) <= 2, member_queries
