import pytest
from rest_framework.test import APIClient

from apps.projects.models import Project
from apps.reviews.models import ReviewAssignment, TestCaseReview
from apps.testcases.models import TestCase
from apps.users.models import User

pytestmark = pytest.mark.django_db


@pytest.fixture
def rounds(settings):
    settings.ROOT_URLCONF = 'apps.testcases.manual_launch_urls'
    owner = User.objects.create_user(username='linked-round-owner')
    first = Project.objects.create(name='Round source', owner=owner)
    second = Project.objects.create(name='Other round project', owner=owner)
    case = TestCase.objects.create(project=first, author=owner, title='Original reviewed case')
    other_case = TestCase.objects.create(project=second, author=owner, title='Unrelated case')
    original = TestCaseReview.objects.create(title='Original rejected round', creator=owner, status='rejected')
    original.projects.add(first)
    original.testcases.add(case)
    ReviewAssignment.objects.create(review=original, reviewer=owner, status='rejected', comment='Original evidence')
    following = TestCaseReview.objects.create(title='Follow-up round', creator=owner, parent_review=original)
    following.projects.add(first)
    following.testcases.add(case)
    ReviewAssignment.objects.create(review=following, reviewer=owner)
    client = APIClient()
    client.force_authenticate(owner)
    return client, original, following, first, second, case, other_case


def test_deleting_linked_original_round_returns_a_useful_error_and_preserves_history(rounds):
    client, original, following, *_ = rounds
    response = client.delete(f'/api/reviews/reviews/{original.pk}/')
    assert response.status_code == 400, response.data
    assert '历史' in str(response.data)
    assert TestCaseReview.objects.filter(pk=original.pk).exists()
    assert TestCaseReview.objects.get(pk=following.pk).parent_review_id == original.pk
    assert ReviewAssignment.objects.get(review=original).comment == 'Original evidence'


@pytest.mark.parametrize('target', ['original', 'following'])
def test_linked_round_cannot_move_its_history_to_another_project_or_case(rounds, target):
    client, original, following, first, second, case, other_case = rounds
    selected = original if target == 'original' else following
    response = client.patch(f'/api/reviews/reviews/{selected.pk}/', {
        'projects': [second.pk], 'testcases': [other_case.pk],
    }, format='json')
    assert response.status_code == 400, response.data
    selected.refresh_from_db()
    assert list(selected.projects.values_list('pk', flat=True)) == [first.pk]
    assert list(selected.testcases.values_list('pk', flat=True)) == [case.pk]
    assert ReviewAssignment.objects.get(review=original).status == 'rejected'
