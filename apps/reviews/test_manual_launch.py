import pytest
from rest_framework.test import APIClient

from apps.projects.models import Project, ProjectMember
from apps.reviews.models import ReviewAssignment, ReviewTemplate, TestCaseReview, TestCaseReviewComment
from apps.testcases.models import TestCase
from apps.users.models import User


@pytest.fixture(autouse=True)
def manual_urlconf(settings):
    settings.ROOT_URLCONF = 'apps.testcases.manual_launch_urls'


pytestmark = pytest.mark.django_db


def _review_case(project, author, title='Review case'):
    return TestCase.objects.create(
        project=project, author=author, title=title, expected_result='Expected',
    )


def _review(owner, project, testcase, reviewer, *, status='pending'):
    review = TestCaseReview.objects.create(title='Review round', creator=owner, status=status)
    review.projects.add(project)
    review.testcases.add(testcase)
    assignment = ReviewAssignment.objects.create(
        review=review, reviewer=reviewer,
        status='rejected' if status == 'rejected' else 'pending',
        comment='Needs edits' if status == 'rejected' else '',
    )
    return review, assignment


def test_project_scoped_reviewer_lookup_returns_only_active_writable_members():
    owner = User.objects.create_user(username='eligible-owner')
    developer = User.objects.create_user(username='eligible-developer')
    viewer = User.objects.create_user(username='eligible-viewer')
    inactive = User.objects.create_user(username='eligible-inactive', is_active=False)
    outsider = User.objects.create_user(username='eligible-outsider')
    project = Project.objects.create(name='Eligible project', owner=owner)
    ProjectMember.objects.create(project=project, user=developer, role='developer')
    ProjectMember.objects.create(project=project, user=viewer, role='viewer')
    ProjectMember.objects.create(project=project, user=inactive, role='tester')
    client = APIClient()
    client.force_authenticate(owner)

    response = client.get('/api/reviews/reviews/eligible-reviewers/', {'projects': project.pk})

    assert response.status_code == 200, response.data
    returned = {row['id'] for row in response.data}
    assert returned == {owner.pk, developer.pk}
    assert viewer.pk not in returned
    assert inactive.pk not in returned
    assert outsider.pk not in returned


def test_testcase_review_comment_requires_case_and_can_be_marked_resolved():
    owner = User.objects.create_user(username='comment-owner')
    reviewer = User.objects.create_user(username='comment-reviewer')
    project = Project.objects.create(name='Comment project', owner=owner)
    ProjectMember.objects.create(project=project, user=reviewer, role='tester')
    testcase = _review_case(project, owner)
    review, _ = _review(owner, project, testcase, reviewer)
    client = APIClient()
    client.force_authenticate(owner)

    missing_case = client.post('/api/reviews/review-comments/', {
        'review': review.pk, 'comment_type': 'testcase', 'content': 'Missing case link',
    }, format='json')
    assert missing_case.status_code == 400
    comment = TestCaseReviewComment.objects.create(
        review=review, testcase=testcase, author=owner, comment_type='testcase', content='Fix this',
    )
    resolved = client.patch(
        f'/api/reviews/review-comments/{comment.pk}/', {'is_resolved': True}, format='json',
    )
    assert resolved.status_code == 200, resolved.data
    comment.refresh_from_db()
    assert comment.is_resolved is True
    assert comment.content == 'Fix this'


def test_rejected_review_followup_is_linked_without_mutating_terminal_round():
    owner = User.objects.create_user(username='followup-owner')
    reviewer = User.objects.create_user(username='followup-reviewer')
    project = Project.objects.create(name='Follow-up project', owner=owner)
    ProjectMember.objects.create(project=project, user=reviewer, role='developer')
    testcase = _review_case(project, owner)
    rejected, assignment = _review(owner, project, testcase, reviewer, status='rejected')
    client = APIClient()
    client.force_authenticate(owner)
    original_updated_at = rejected.updated_at

    response = client.post('/api/reviews/reviews/', {
        'title': 'Round two',
        'projects': [project.pk],
        'testcases': [testcase.pk],
        'reviewers': [reviewer.pk],
        'parent_review_id': rejected.pk,
    }, format='json')

    assert response.status_code == 201, response.data
    followup = TestCaseReview.objects.get(pk=response.data['id'])
    assert followup.parent_review_id == rejected.pk
    assert followup.status == 'pending'
    assert followup.reviewers.get() == reviewer
    rejected.refresh_from_db()
    assignment.refresh_from_db()
    assert rejected.status == 'rejected'
    assert rejected.updated_at == original_updated_at
    assert assignment.status == 'rejected'
    assert assignment.comment == 'Needs edits'


def test_review_template_update_accepts_and_preserves_all_project_links():
    owner = User.objects.create_user(username='template-owner')
    project = Project.objects.create(name='Template project one', owner=owner)
    second = Project.objects.create(name='Template project two', owner=owner)
    template = ReviewTemplate.objects.create(name='Multi-project template', creator=owner)
    template.project.set([project, second])
    client = APIClient()
    client.force_authenticate(owner)

    response = client.patch(
        f'/api/reviews/review-templates/{template.pk}/',
        {'project': [project.pk, second.pk]}, format='json',
    )

    assert response.status_code == 200, response.data
    template.refresh_from_db()
    assert set(template.project.values_list('pk', flat=True)) == {project.pk, second.pk}
