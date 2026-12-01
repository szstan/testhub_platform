"""Query and permission regressions for version write-capability DTOs."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework import status
from rest_framework.test import APIClient

from apps.projects.models import Project, ProjectMember
from apps.users.models import User
from apps.versions.models import Version
from apps.versions.serializers import VersionSerializer

pytestmark = pytest.mark.django_db


def _version_scope_fixture(version_count):
    owner = User.objects.create_user(username='rev006-version-owner')
    actor = User.objects.create_user(username='rev006-version-actor')
    hidden_owner = User.objects.create_user(username='rev006-hidden-owner')
    visible = Project.objects.create(name='REV006 visible project', owner=owner)
    hidden = Project.objects.create(name='REV006 hidden project', owner=hidden_owner)
    ProjectMember.objects.create(project=visible, user=actor, role='developer')
    versions = []
    for index in range(version_count):
        version = Version.objects.create(
            name=f'REV006-{index:02d}', created_by=owner,
        )
        version.projects.set([visible, hidden])
        versions.append(version)

    client = APIClient()
    client.force_authenticate(actor)
    return actor, client, hidden, visible, versions


def _permission_aggregate_query_count(queries):
    return sum(
        'versions_projects' in query['sql'].lower()
        and 'as "total"' in query['sql'].lower()
        for query in queries
    )


def test_version_list_and_project_list_have_bounded_can_write_aggregate_queries():
    _, client, _, visible, versions = _version_scope_fixture(10)
    measurements = {}

    for label, url in (
        ('one', '/api/versions/?search=REV006-00'),
        ('ten', '/api/versions/'),
        ('project_ten', f'/api/versions/projects/{visible.pk}/versions/'),
    ):
        with CaptureQueriesContext(connection) as queries:
            response = client.get(url)
        assert response.status_code == status.HTTP_200_OK
        rows = response.data['results'] if isinstance(response.data, dict) else response.data
        assert len(rows) == (1 if label == 'one' else len(versions))
        assert all(row['can_write'] is False for row in rows)
        measurements[label] = _permission_aggregate_query_count(queries)

    assert max(measurements.values()) <= 1, measurements


def test_project_version_can_write_includes_hidden_projects_and_uses_live_membership():
    actor, client, hidden, visible, versions = _version_scope_fixture(3)
    url = f'/api/versions/projects/{visible.pk}/versions/'

    response = client.get(url)
    assert response.status_code == status.HTTP_200_OK
    assert all(row['can_write'] is False for row in response.data)
    assert all(
        [project['id'] for project in row['projects']] == [visible.pk]
        for row in response.data
    )

    ProjectMember.objects.create(project=hidden, user=actor, role='developer')
    refreshed = client.get(url)
    assert refreshed.status_code == status.HTTP_200_OK
    assert all(row['can_write'] is True for row in refreshed.data)
    assert all(
        {project['id'] for project in row['projects']} == {visible.pk, hidden.pk}
        for row in refreshed.data
    )

    ProjectMember.objects.filter(project=hidden, user=actor).delete()
    next_request = client.get('/api/versions/')
    assert next_request.status_code == status.HTTP_200_OK
    next_rows = next_request.data['results'] if isinstance(next_request.data, dict) else next_request.data
    visible_rows = [
        row for row in next_rows
        if row['id'] in {version.pk for version in versions}
    ]
    assert len(visible_rows) == len(versions)
    assert all(row['can_write'] is False for row in visible_rows)


def test_unannotated_version_serializer_keeps_standalone_permission_behavior():
    actor, client, hidden, visible, versions = _version_scope_fixture(1)
    version = versions[0]
    request = client.get(f'/api/versions/{version.pk}/').wsgi_request

    assert VersionSerializer(version, context={'request': request}).data['can_write'] is False
    ProjectMember.objects.create(project=hidden, user=actor, role='tester')
    assert VersionSerializer(version, context={'request': request}).data['can_write'] is True
