import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from apps.projects.models import Project, ProjectMember
from apps.testcases import models as testcase_models
from apps.users.models import User

pytestmark = pytest.mark.django_db


def _project_member_acl_query_count(queries):
    return sum('project_members' in query['sql'].lower() for query in queries)


def _list_testcases(client, project, page_size):
    with CaptureQueriesContext(connection) as queries:
        response = client.get('/api/testcases/', {
            'project': str(project.pk),
            'page_size': page_size,
        })
    assert response.status_code == 200, response.data
    assert len(response.data['results']) == page_size
    return _project_member_acl_query_count(queries)


def test_non_owner_testcase_write_permission_queries_do_not_scale_with_rows(settings):
    settings.ROOT_URLCONF = 'apps.testcases.manual_launch_urls'
    owner = User.objects.create_user(username='r2-acl-case-owner')
    member = User.objects.create_user(username='r2-acl-case-member')
    project = Project.objects.create(name='R2 testcase ACL query project', owner=owner)
    ProjectMember.objects.create(project=project, user=member, role='tester')
    testcase_models.TestCase.objects.bulk_create([
        testcase_models.TestCase(
            project=project,
            author=owner,
            title=f'R2 testcase {index}',
            expected_result='Expected',
        )
        for index in range(100)
    ])
    client = APIClient()
    client.force_authenticate(member)

    small_count = _list_testcases(client, project, 10)
    large_count = _list_testcases(client, project, 100)

    assert max(small_count, large_count) <= 3, (
        'project-member ACL queries must stay bounded for a non-owner member; '
        f'10 rows={small_count}, 100 rows={large_count}'
    )
    assert large_count <= small_count + 1, (
        f'ACL queries grew with testcase rows: 10 rows={small_count}, 100 rows={large_count}'
    )


def test_testcase_list_write_access_is_batched_per_project_and_respects_viewers(settings):
    settings.ROOT_URLCONF = 'apps.testcases.manual_launch_urls'
    owner_a = User.objects.create_user(username='r2-project-owner-a')
    owner_b = User.objects.create_user(username='r2-project-owner-b')
    member = User.objects.create_user(username='r2-cross-project-member')
    project_a = Project.objects.create(name='R2 writable project', owner=owner_a)
    project_b = Project.objects.create(name='R2 viewer project', owner=owner_b)
    ProjectMember.objects.create(project=project_a, user=member, role='admin')
    ProjectMember.objects.create(project=project_b, user=member, role='viewer')
    testcase_a = testcase_models.TestCase.objects.create(
        project=project_a, author=owner_a, title='Writable case', expected_result='Expected',
    )
    testcase_b = testcase_models.TestCase.objects.create(
        project=project_b, author=owner_b, title='Viewer case', expected_result='Expected',
    )
    client = APIClient()
    client.force_authenticate(member)

    response = client.get('/api/testcases/', {
        'project': f'{project_a.pk},{project_b.pk}',
        'page_size': 100,
    })

    assert response.status_code == 200, response.data
    can_write_by_project = {
        row['project']['id']: row['project']['can_write']
        for row in response.data['results']
    }
    assert can_write_by_project == {project_a.pk: True, project_b.pk: False}
    assert {row['id'] for row in response.data['results']} == {testcase_a.pk, testcase_b.pk}

    owner_client = APIClient()
    owner_client.force_authenticate(owner_a)
    owner_response = owner_client.get('/api/testcases/', {'project': str(project_a.pk)})
    assert owner_response.status_code == 200, owner_response.data
    assert owner_response.data['results'][0]['project']['can_write'] is True

    staff = User.objects.create_user(username='r2-project-staff', is_staff=True)
    staff_client = APIClient()
    staff_client.force_authenticate(staff)
    staff_response = staff_client.get('/api/testcases/', {
        'project': f'{project_a.pk},{project_b.pk}',
        'page_size': 100,
    })
    assert staff_response.status_code == 200, staff_response.data
    assert all(row['project']['can_write'] for row in staff_response.data['results'])
