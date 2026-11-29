"""API case cancellation, suite recovery cost, and legacy execution regressions."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from apps.api_testing.case_tasks import execute_api_case_execution
from apps.api_testing.models import (
    ApiCaseExecution,
    ApiCollection,
    ApiProject,
    ApiRequest,
    ApiTestCase,
    ApiTestCaseStep,
    TestExecution,
    TestSuite,
    TestSuiteCase,
    TestSuiteRequest,
)
from apps.api_testing.test_api_cases import _response
from apps.api_testing.utils import execute_test_suite
from apps.core.scheduler import ScheduleClaimLost


@pytest.fixture
def api_graph(db):
    user = get_user_model().objects.create_user(username='review-api-lifecycle-owner')
    project = ApiProject.objects.create(
        name='Lifecycle project', project_type='HTTP', status='IN_PROGRESS', owner=user,
    )
    collection = ApiCollection.objects.create(name='Lifecycle collection', project=project)
    api_request = ApiRequest.objects.create(
        collection=collection,
        name='Lifecycle request',
        method='GET',
        url='https://api.example.test/resource',
        created_by=user,
    )
    client = APIClient()
    client.force_authenticate(user=user)
    return SimpleNamespace(user=user, project=project, collection=collection, request=api_request, client=client)


def _create_case(graph, *, name='Lifecycle case', step_count=1):
    case = ApiTestCase.objects.create(project=graph.project, name=name, created_by=graph.user)
    ApiTestCaseStep.objects.bulk_create([
        ApiTestCaseStep(test_case=case, request=graph.request, name=f'Step {index}', order=index)
        for index in range(step_count)
    ])
    return case


def _execution(graph, case, *, status='PENDING'):
    return ApiCaseExecution.objects.create(
        project=graph.project,
        test_case=case,
        test_case_name=case.name,
        executed_by=graph.user,
        status=status,
    )


def _client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def test_cancel_is_project_scoped_and_queued_execution_never_sends_http(api_graph):
    case = _create_case(api_graph)
    execution = _execution(api_graph, case)
    url = f'/api/api-testing/case-executions/{execution.pk}/cancel/'
    outsider = get_user_model().objects.create_user(username='review-api-lifecycle-outsider')

    denied = _client(outsider).post(url, {}, format='json')
    assert denied.status_code == 404
    execution.refresh_from_db()
    assert execution.status == 'PENDING'
    assert execution.cancel_requested is False

    member = get_user_model().objects.create_user(username='review-api-lifecycle-member')
    api_graph.project.members.add(member)
    cancelled = _client(member).post(url, {}, format='json')
    assert cancelled.status_code == 200, cancelled.data
    assert cancelled.data['status'] == 'CANCELLED'
    assert cancelled.data['cancel_requested'] is True

    execution.refresh_from_db()
    assert execution.status == 'CANCELLED'
    assert execution.cancel_requested is True
    with patch('apps.api_testing.utils.guarded_request') as transport:
        outcome = execute_api_case_execution.run(execution.pk)
    assert outcome['status'] == 'CANCELLED'
    assert outcome['duplicate'] is True
    transport.assert_not_called()


def test_running_cancel_stops_at_next_step_after_inflight_http_finishes(api_graph):
    case = _create_case(api_graph, step_count=2)
    execution = _execution(api_graph, case)
    url = f'/api/api-testing/case-executions/{execution.pk}/cancel/'
    calls = []

    def send_request(**kwargs):
        calls.append(kwargs)
        response = api_graph.client.post(url, {}, format='json')
        assert response.status_code == 200, response.data
        assert response.data['status'] == 'CANCELLED'
        return _response()

    with patch('apps.api_testing.utils.validate_outbound_url', side_effect=lambda value, **kwargs: value), patch(
        'apps.api_testing.utils.guarded_request', side_effect=send_request,
    ) as transport:
        outcome = execute_api_case_execution.run(execution.pk)

    execution.refresh_from_db()
    assert outcome['status'] == 'CANCELLED'
    assert outcome['cancelled'] is True
    assert execution.status == 'CANCELLED'
    assert execution.cancel_requested is True
    assert len(calls) == transport.call_count == 1


def test_late_http_ack_does_not_overwrite_cancelled_terminal_state(api_graph):
    case = _create_case(api_graph)
    execution = _execution(api_graph, case)
    url = f'/api/api-testing/case-executions/{execution.pk}/cancel/'

    def finish_after_cancel(**kwargs):
        response = api_graph.client.post(url, {}, format='json')
        assert response.status_code == 200
        assert response.data['status'] == 'CANCELLED'
        return _response()

    with patch('apps.api_testing.utils.validate_outbound_url', side_effect=lambda value, **kwargs: value), patch(
        'apps.api_testing.utils.guarded_request', side_effect=finish_after_cancel,
    ):
        outcome = execute_api_case_execution.run(execution.pk)

    execution.refresh_from_db()
    assert outcome['status'] == execution.status == 'CANCELLED'
    assert outcome['superseded'] is True
    assert execution.cancel_requested is True
    assert execution.failed_steps == 0


def test_cancel_after_completion_is_idempotent_and_keeps_completed_status(api_graph):
    case = _create_case(api_graph)
    execution = _execution(api_graph, case, status='COMPLETED')

    response = api_graph.client.post(
        f'/api/api-testing/case-executions/{execution.pk}/cancel/', {}, format='json',
    )

    assert response.status_code == 200, response.data
    assert response.data['status'] == 'COMPLETED'
    assert response.data['cancel_requested'] is False
    execution.refresh_from_db()
    assert execution.status == 'COMPLETED'
    assert execution.cancel_requested is False


def test_suite_schedule_claim_loss_is_cancelled_without_failed_unsent_request(api_graph):
    suite = TestSuite.objects.create(project=api_graph.project, name='Cancelled suite', created_by=api_graph.user)
    TestSuiteRequest.objects.create(test_suite=suite, request=api_graph.request, order=0)
    checks = 0

    def lose_claim():
        nonlocal checks
        checks += 1
        if checks == 2:
            raise ScheduleClaimLost('scheduler claim lost')

    with patch('apps.api_testing.utils.guarded_request') as transport:
        with pytest.raises(ScheduleClaimLost, match='scheduler claim lost'):
            execute_test_suite(suite, None, api_graph.user, cancel_check=lose_claim)

    execution = TestExecution.objects.get(test_suite=suite)
    assert execution.status == 'CANCELLED'
    assert execution.total_requests == 1
    assert execution.passed_requests == 0
    assert execution.failed_requests == 0
    assert execution.results == []
    transport.assert_not_called()


def test_suite_case_steps_are_prefetched_with_request_relations(api_graph):
    suite = TestSuite.objects.create(project=api_graph.project, name='Prefetched suite', created_by=api_graph.user)
    for index in range(4):
        case = _create_case(api_graph, name=f'Prefetched case {index}', step_count=2)
        TestSuiteCase.objects.create(test_suite=suite, test_case=case, order=index)

    with patch('apps.api_testing.utils.validate_outbound_url', side_effect=lambda value, **kwargs: value), patch(
        'apps.api_testing.utils.guarded_request', return_value=_response(),
    ) as transport, CaptureQueriesContext(connection) as queries:
        outcome = execute_test_suite(suite, None, api_graph.user)

    assert outcome['success'] is True
    assert transport.call_count == 8
    step_queries = [query['sql'] for query in queries if 'api_test_case_steps' in query['sql'].lower()]
    assert len(step_queries) == 1, step_queries


def test_suite_direct_requests_reuse_the_locked_collection_and_project(api_graph):
    suite = TestSuite.objects.create(project=api_graph.project, name='Direct request suite', created_by=api_graph.user)
    for index in range(8):
        request = ApiRequest.objects.create(
            collection=api_graph.collection, name=f'Direct request {index}', method='GET',
            url='https://api.example.test/resource', created_by=api_graph.user,
        )
        TestSuiteRequest.objects.create(test_suite=suite, request=request, order=index)

    with patch('apps.api_testing.utils.validate_outbound_url', side_effect=lambda value, **kwargs: value), patch(
        'apps.api_testing.utils.guarded_request', return_value=_response(),
    ) as transport, CaptureQueriesContext(connection) as queries:
        outcome = execute_test_suite(suite, None, api_graph.user)

    assert outcome['success'] is True
    assert transport.call_count == 8
    collection_from = f'FROM {connection.ops.quote_name(ApiCollection._meta.db_table)}'
    project_from = f'FROM {connection.ops.quote_name(ApiProject._meta.db_table)}'
    collection_queries = [item['sql'] for item in queries if collection_from in item['sql']]
    project_queries = [item['sql'] for item in queries if project_from in item['sql']]
    assert len(collection_queries) == 1, collection_queries
    assert len(project_queries) == 1, project_queries


def test_legacy_execution_without_fingerprint_uses_compatible_safe_runner(api_graph):
    case = _create_case(api_graph)
    execution = _execution(api_graph, case)

    with patch('apps.api_testing.utils.validate_outbound_url', side_effect=lambda value, **kwargs: value), patch(
        'apps.api_testing.utils.guarded_request', return_value=_response(),
    ) as transport:
        outcome = execute_api_case_execution.run(execution.pk)

    execution.refresh_from_db()
    assert outcome['status'] == execution.status == 'COMPLETED'
    assert transport.call_count == 1
    assert transport.call_args.kwargs['url'] == api_graph.request.url
