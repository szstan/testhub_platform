"""Legacy case-membership actions must share the new atomic suite boundary."""
import pytest

from apps.ui_automation.models import TestExecution as UiExecution, TestSuiteTestCase as Membership
from apps.ui_automation.tests.test_launch_usability_suite_membership import scope, member_ids

pytestmark = pytest.mark.django_db

@pytest.mark.parametrize('action', ['add_test_case', 'remove_test_case', 'update_test_case_order'])
def test_legacy_membership_routes_cannot_bypass_active_suite_guard(scope, action):
    UiExecution.objects.create(project=scope.project, test_suite=scope.suite, status='RUNNING', executed_by=scope.owner)
    url = scope.url + action + '/'
    if action == 'add_test_case':
        response = scope.client.post(url, {'test_case_id': scope.second.pk, 'order': 0}, format='json')
    elif action == 'remove_test_case':
        response = scope.client.delete(url, {'test_case_id': scope.first.pk}, format='json')
    else:
        response = scope.client.post(url, {'test_case_orders': [{'test_case_id': scope.first.pk, 'order': 3}]}, format='json')
    assert response.status_code == 400, response.data
    assert member_ids(scope.suite) == [scope.first.pk]
    assert Membership.objects.get(test_suite=scope.suite, test_case=scope.first).order == 0

def test_invalid_legacy_reorder_does_not_partially_change_saved_order(scope):
    response = scope.client.post(scope.url + 'update_test_case_order/', {
        'test_case_orders': [
            {'test_case_id': scope.first.pk, 'order': 8},
            {'test_case_id': 999999, 'order': 9},
        ],
    }, format='json')
    assert response.status_code == 400, response.data
    assert Membership.objects.get(test_suite=scope.suite, test_case=scope.first).order == 0
