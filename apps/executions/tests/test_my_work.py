import pytest
from rest_framework.test import APIClient

from apps.defects.models import Defect
from apps.executions.models import ExecutionJob, TestPlan as Plan
from apps.projects.models import Project, ProjectMember
from apps.reviews.models import TestCaseReview as Review, ReviewAssignment
from apps.users.models import User


@pytest.mark.django_db
def test_work_queue_uses_current_roles_and_excludes_partially_visible_reviews_and_plans():
    owner = User.objects.create_user(username='inbox-owner')
    reader = User.objects.create_user(username='inbox-reader')
    private = Project.objects.create(name='private', owner=owner)
    shared = Project.objects.create(name='shared', owner=owner)
    member = ProjectMember.objects.create(project=shared, user=reader, role='developer')
    for project in (private, shared):
        plan = Plan.objects.create(name='Plan', creator=owner)
        plan.projects.add(project, shared)
        plan.assignees.add(reader)
        review = Review.objects.create(title='Review', creator=owner)
        review.projects.add(project, shared)
        ReviewAssignment.objects.create(review=review, reviewer=reader)
        Defect.objects.create(project=project, title='Defect', reporter=owner, severity='critical', assignee=reader)
        ExecutionJob.objects.create(project=project, requested_by=owner, source_type='ci', source_id='example', status='failed')
    client = APIClient()
    url = '/api/executions/my-work/'
    assert client.get(url).status_code in (401, 403)

    def counts(user):
        client.force_authenticate(user)
        res = client.get(url)
        assert res.status_code == 200 and res.data['actor'] == user.pk
        assert 'no-store' in res['Cache-Control']
        return {c['key']: c['count'] for c in res.data['cards']}

    assert counts(reader) == {'plans': 1, 'reviews': 1, 'assigned': 1, 'verify': 0, 'failed': 1}
    assert counts(owner)['severe'] == 2
    member.role = 'admin'
    member.save()
    assert counts(reader)['severe'] == 1
    member.delete()
    assert not any(counts(reader).values())
    owner.is_staff = True
    owner.save()
    assert 'queued' in counts(owner)
