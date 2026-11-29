import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.app_automation.models import AppProject, AppTestCase, AppTestExecution
from apps.app_automation.views.dashboard_views import AppDashboardViewSet
from apps.users.models import User


@pytest.mark.django_db
def test_dashboard_pass_rate_uses_only_evaluated_execution_outcomes():
    user = User.objects.create_user(username='review-app-dashboard', password='pass')
    project = AppProject.objects.create(name='review app dashboard', owner=user)
    case = AppTestCase.objects.create(project=project, name='dashboard case', created_by=user)
    outcomes = [
        ('success', 'passed'),
        ('failed', 'failed'),
        ('error', 'failed'),
        ('completed', 'passed'),
        ('completed', 'failed'),
        ('pending', None),
        ('running', None),
        ('cancelled', None),
    ]
    for execution_status, result in outcomes:
        AppTestExecution.objects.create(
            test_case=case,
            user=user,
            engine='legacy',
            status=execution_status,
            result=result,
        )

    request = APIRequestFactory().get('/api/app-automation/dashboard/statistics/')
    force_authenticate(request, user=user)
    response = AppDashboardViewSet.as_view({'get': 'statistics'})(request)
    executions = response.data['data']['executions']

    assert response.status_code == 200
    assert executions['total'] == 8
    assert executions['success'] == 2
    assert executions['failed'] == 3
    assert executions['evaluated_count'] == 5
    assert executions['pass_rate'] == 40.0
