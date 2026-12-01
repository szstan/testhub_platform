"""Regression for aggregate write capability in the version read DTO."""

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from apps.projects.models import Project, ProjectMember
from apps.users.models import User
from apps.versions.models import Version

pytestmark = pytest.mark.django_db


def test_version_can_write_requires_current_write_access_to_every_linked_project():
    owner = User.objects.create_user(username='ux-vv-owner')
    actor = User.objects.create_user(username='ux-vv-actor')
    other_owner = User.objects.create_user(username='ux-vv-other-owner')
    writable = Project.objects.create(name='UX writable', owner=owner)
    readonly = Project.objects.create(name='UX readonly', owner=other_owner)
    hidden = Project.objects.create(name='UX hidden', owner=other_owner)
    ProjectMember.objects.create(project=writable, user=actor, role='developer')
    ProjectMember.objects.create(project=readonly, user=actor, role='viewer')
    version = Version.objects.create(name='UX shared version', created_by=owner)
    version.projects.set([writable, readonly, hidden])

    client = APIClient()
    client.force_authenticate(actor)

    response = client.get('/api/versions/')
    assert response.status_code == status.HTTP_200_OK
    row = next(item for item in response.data['results'] if item['id'] == version.pk)
    assert {project['id'] for project in row['projects']} == {writable.pk, readonly.pk}
    assert row['can_write'] is False

    # The DTO must use live membership state, not a cross-request permission cache.
    ProjectMember.objects.filter(project=readonly, user=actor).update(role='tester')
    partial = client.get('/api/versions/')
    assert partial.status_code == status.HTTP_200_OK
    partial_row = next(item for item in partial.data['results'] if item['id'] == version.pk)
    assert partial_row['can_write'] is False

    ProjectMember.objects.create(project=hidden, user=actor, role='developer')
    refreshed = client.get('/api/versions/')
    assert refreshed.status_code == status.HTTP_200_OK
    refreshed_row = next(item for item in refreshed.data['results'] if item['id'] == version.pk)
    assert refreshed_row['can_write'] is True

    ProjectMember.objects.filter(project=hidden, user=actor).delete()
    detail = client.get(f'/api/versions/{version.pk}/')
    assert detail.status_code == status.HTTP_200_OK
    assert detail.data['can_write'] is False
    assert client.delete(f'/api/versions/{version.pk}/').status_code == status.HTTP_403_FORBIDDEN
