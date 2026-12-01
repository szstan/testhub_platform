import pytest
from rest_framework.test import APIClient

from apps.app_automation.models import AppProject, AppTestCase, AppTestExecution, AppTestSuite
from apps.users.models import User


@pytest.mark.django_db
def test_execution_report_filters_accept_status_and_id_lists_without_crossing_tenant_scope():
    owner = User.objects.create_user(username='app-report-filter-owner')
    other = User.objects.create_user(username='app-report-filter-other')
    project = AppProject.objects.create(name='Report filter project', owner=owner)
    case = AppTestCase.objects.create(name='Report filter case', project=project)
    selected = [
        AppTestExecution.objects.create(test_case=case, user=owner, status='completed', result='unverified'),
        AppTestExecution.objects.create(test_case=case, user=owner, status='error'),
        AppTestExecution.objects.create(test_case=case, user=owner, status='stopped'),
        AppTestExecution.objects.create(test_case=case, user=owner, status='success'),
        AppTestExecution.objects.create(test_case=case, user=owner, status='failed'),
    ]
    AppTestExecution.objects.create(test_case=case, user=owner, status='pending')
    AppTestExecution.objects.create(test_case=case, user=other, status='completed', result='passed')

    client = APIClient()
    client.force_authenticate(owner)
    response = client.get('/api/app-automation/executions/', {
        'status__in': 'completed,error,stopped,success,failed',
        'id__in': ','.join(str(item.pk) for item in selected),
    })

    assert response.status_code == 200, response.data
    assert {item['id'] for item in response.data['results']} == {item.pk for item in selected}


@pytest.mark.django_db
def test_suite_report_filter_accepts_terminal_execution_statuses():
    owner = User.objects.create_user(username='app-suite-report-filter-owner')
    other = User.objects.create_user(username='app-suite-report-filter-other')
    project = AppProject.objects.create(name='Suite report filter project', owner=owner)
    terminal = [
        AppTestSuite.objects.create(name='Completed suite', project=project, execution_status='completed'),
        AppTestSuite.objects.create(name='Error suite', project=project, execution_status='error'),
        AppTestSuite.objects.create(name='Legacy success suite', project=project, execution_status='success'),
        AppTestSuite.objects.create(name='Legacy failed suite', project=project, execution_status='failed'),
    ]
    AppTestSuite.objects.create(name='Running suite', project=project, execution_status='running')
    AppTestSuite.objects.create(name='Other tenant suite', project=AppProject.objects.create(name='Other project', owner=other), execution_status='completed')

    client = APIClient()
    client.force_authenticate(owner)
    response = client.get('/api/app-automation/test-suites/', {
        'execution_status__in': 'completed,error,success,failed',
    })

    assert response.status_code == 200, response.data
    assert {item['id'] for item in response.data['results']} == {item.pk for item in terminal}


@pytest.mark.django_db
def test_execution_report_outcome_filter_matches_completed_results_and_compatible_legacy_rows():
    owner = User.objects.create_user(username='app-outcome-filter-owner')
    other = User.objects.create_user(username='app-outcome-filter-other')
    project = AppProject.objects.create(name='Outcome filter project', owner=owner)
    other_project = AppProject.objects.create(name='Other outcome project', owner=other)
    case = AppTestCase.objects.create(name='Outcome filter case', project=project)
    other_case = AppTestCase.objects.create(name='Other outcome case', project=other_project)

    passed = AppTestExecution.objects.create(
        test_case=case, user=owner, status='completed', result='passed',
    )
    failed = AppTestExecution.objects.create(
        test_case=case, user=owner, status='completed', result='failed',
    )
    legacy_passed = AppTestExecution.objects.create(
        test_case=case, user=owner, status='success', result=None,
    )
    legacy_failed = AppTestExecution.objects.create(
        test_case=case, user=owner, status='failed', result=None,
    )
    AppTestExecution.objects.create(
        test_case=case, user=owner, status='success', result='failed',
    )
    AppTestExecution.objects.create(
        test_case=case, user=owner, status='failed', result='passed',
    )
    AppTestExecution.objects.create(
        test_case=case, user=owner, status='running', result='passed',
    )
    AppTestExecution.objects.create(
        test_case=other_case, user=other, status='completed', result='passed',
    )

    client = APIClient()
    client.force_authenticate(owner)
    passed_response = client.get('/api/app-automation/executions/', {'result': 'passed'})
    failed_response = client.get('/api/app-automation/executions/', {'result': 'failed'})

    assert passed_response.status_code == 200, passed_response.data
    assert failed_response.status_code == 200, failed_response.data
    assert {item['id'] for item in passed_response.data['results']} == {passed.pk, legacy_passed.pk}
    assert {item['id'] for item in failed_response.data['results']} == {failed.pk, legacy_failed.pk}


@pytest.mark.django_db
def test_suite_report_outcome_filter_matches_completed_results_and_compatible_legacy_rows():
    owner = User.objects.create_user(username='app-suite-outcome-owner')
    other = User.objects.create_user(username='app-suite-outcome-other')
    project = AppProject.objects.create(name='Suite outcome project', owner=owner)
    other_project = AppProject.objects.create(name='Other suite outcome project', owner=other)

    passed = AppTestSuite.objects.create(
        name='Passed suite', project=project, execution_status='completed', execution_result='passed',
    )
    failed = AppTestSuite.objects.create(
        name='Failed suite', project=project, execution_status='completed', execution_result='failed',
    )
    legacy_passed = AppTestSuite.objects.create(
        name='Legacy passed suite', project=project, execution_status='success', execution_result=None,
    )
    legacy_failed = AppTestSuite.objects.create(
        name='Legacy failed suite', project=project, execution_status='failed', execution_result=None,
    )
    AppTestSuite.objects.create(
        name='Conflicting passed suite', project=project,
        execution_status='success', execution_result='failed',
    )
    AppTestSuite.objects.create(
        name='Conflicting failed suite', project=project,
        execution_status='failed', execution_result='passed',
    )
    AppTestSuite.objects.create(
        name='Error suite with outcome tag', project=project,
        execution_status='error', execution_result='failed',
    )
    AppTestSuite.objects.create(
        name='Other tenant suite', project=other_project,
        execution_status='completed', execution_result='passed',
    )

    client = APIClient()
    client.force_authenticate(owner)
    passed_response = client.get('/api/app-automation/test-suites/', {'execution_result': 'passed'})
    failed_response = client.get('/api/app-automation/test-suites/', {'execution_result': 'failed'})

    assert passed_response.status_code == 200, passed_response.data
    assert failed_response.status_code == 200, failed_response.data
    assert {item['id'] for item in passed_response.data['results']} == {passed.pk, legacy_passed.pk}
    assert {item['id'] for item in failed_response.data['results']} == {failed.pk, legacy_failed.pk}
