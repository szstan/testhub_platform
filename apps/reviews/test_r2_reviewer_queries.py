import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from apps.projects.models import Project, ProjectMember
from apps.users.models import User

pytestmark = pytest.mark.django_db


def _project_member_acl_query_count(queries):
    return sum('project_members' in query['sql'].lower() for query in queries)


def _eligible_reviewer_count(client, project):
    with CaptureQueriesContext(connection) as queries:
        response = client.get('/api/reviews/reviews/eligible-reviewers/', {
            'projects': str(project.pk),
        })
    assert response.status_code == 200, response.data
    return len(response.data), _project_member_acl_query_count(queries)


def test_eligible_reviewer_acl_queries_do_not_scale_with_candidate_count(settings):
    settings.ROOT_URLCONF = 'apps.testcases.manual_launch_urls'
    requester = User.objects.create_user(username='r2-review-requester')
    small_project = Project.objects.create(name='R2 small reviewer scope', owner=requester)
    large_project = Project.objects.create(name='R2 large reviewer scope', owner=requester)

    small_usernames = [f'r2-small-reviewer-{index:02d}' for index in range(10)]
    User.objects.bulk_create([User(username=username) for username in small_usernames])
    small_users = list(User.objects.filter(username__in=small_usernames).order_by('username'))
    large_usernames = [f'r2-large-reviewer-{index:03d}' for index in range(250)]
    User.objects.bulk_create([User(username=username) for username in large_usernames])
    large_users = list(User.objects.filter(username__in=large_usernames).order_by('username'))
    ProjectMember.objects.bulk_create([
        ProjectMember(project=small_project, user=user, role='developer')
        for user in small_users
    ] + [
        ProjectMember(project=large_project, user=user, role='developer')
        for user in large_users
    ])
    client = APIClient()
    client.force_authenticate(requester)

    small_result_count, small_acl_queries = _eligible_reviewer_count(client, small_project)
    large_result_count, large_acl_queries = _eligible_reviewer_count(client, large_project)

    assert small_result_count == 11
    assert large_result_count == 251
    assert max(small_acl_queries, large_acl_queries) <= 3, (
        'project-member ACL queries must remain bounded across reviewer candidates; '
        f'10 candidates={small_acl_queries}, 250 candidates={large_acl_queries}'
    )
    assert large_acl_queries <= small_acl_queries + 1, (
        'ACL query count grew with reviewer candidates; '
        f'10 candidates={small_acl_queries}, 250 candidates={large_acl_queries}'
    )


def test_explicit_multi_project_reviewer_scope_requires_write_access_everywhere(settings):
    settings.ROOT_URLCONF = 'apps.testcases.manual_launch_urls'
    requester = User.objects.create_user(username='r2-multi-requester')
    second_owner = User.objects.create_user(username='r2-multi-second-owner')
    project_a = Project.objects.create(name='R2 selected project A', owner=requester)
    project_b = Project.objects.create(name='R2 selected project B', owner=second_owner)
    ProjectMember.objects.create(project=project_b, user=requester, role='admin')
    ProjectMember.objects.create(project=project_a, user=second_owner, role='tester')

    full_scope = []
    for role in ('admin', 'developer', 'tester'):
        user = User.objects.create_user(username=f'r2-full-{role}')
        ProjectMember.objects.bulk_create([
            ProjectMember(project=project_a, user=user, role=role),
            ProjectMember(project=project_b, user=user, role=role),
        ])
        full_scope.append(user)

    partial_a = User.objects.create_user(username='r2-partial-a')
    partial_b = User.objects.create_user(username='r2-partial-b')
    viewer = User.objects.create_user(username='r2-viewer-both')
    inactive = User.objects.create_user(username='r2-inactive-full', is_active=False)
    staff = User.objects.create_user(username='r2-active-staff', is_staff=True)
    superuser = User.objects.create_user(username='r2-active-superuser', is_superuser=True)
    inactive_staff = User.objects.create_user(
        username='r2-inactive-staff', is_staff=True, is_active=False,
    )
    inactive_superuser = User.objects.create_user(
        username='r2-inactive-superuser', is_superuser=True, is_active=False,
    )
    outsider = User.objects.create_user(username='r2-outsider')
    ProjectMember.objects.bulk_create([
        ProjectMember(project=project_a, user=partial_a, role='developer'),
        ProjectMember(project=project_b, user=partial_b, role='tester'),
        ProjectMember(project=project_a, user=viewer, role='viewer'),
        ProjectMember(project=project_b, user=viewer, role='viewer'),
        ProjectMember(project=project_a, user=inactive, role='admin'),
        ProjectMember(project=project_b, user=inactive, role='admin'),
    ])
    client = APIClient()
    client.force_authenticate(requester)

    response = client.get('/api/reviews/reviews/eligible-reviewers/', {
        'projects': f'{project_a.pk},{project_b.pk}',
    })

    assert response.status_code == 200, response.data
    eligible_usernames = {row['username'] for row in response.data}
    assert eligible_usernames == {
        requester.username,
        second_owner.username,
        *(user.username for user in full_scope),
        staff.username,
        superuser.username,
    }
    assert not eligible_usernames.intersection({
        partial_a.username,
        partial_b.username,
        viewer.username,
        inactive.username,
        inactive_staff.username,
        inactive_superuser.username,
        outsider.username,
    })
