from datetime import timedelta
from threading import Event, Thread
from unittest.mock import Mock, patch

import pytest
from django.db import close_old_connections, connection, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.api_testing.case_tasks import _accept_api_case_request, execute_api_case_execution
from apps.api_testing.models import (
    ApiCaseExecution,
    ScheduledTask,
    TaskExecutionLog,
    TestExecution as SuiteExecution,
)
from apps.api_testing.models import TestSuite as ApiSuite, TestSuiteRequest as SuiteRequest
from apps.api_testing.test_api_cases import _response
from apps.api_testing.test_review_api_lifecycle import api_graph, _create_case, _execution
from apps.api_testing.utils import ApiCaseExecutionCancelled, execute_test_suite
from apps.core.scheduler import ScheduleClaimLost, claim_due_task


def test_cancel_during_request_preparation_never_sends_a_new_http_request(api_graph):
    case = _create_case(api_graph)
    execution = _execution(api_graph, case)

    def cancel_during_target_validation(url, **kwargs):
        response = api_graph.client.post(
            f'/api/api-testing/case-executions/{execution.pk}/cancel/', {}, format='json')
        assert response.status_code == 200
        return url

    with patch('apps.api_testing.utils.validate_outbound_url', side_effect=cancel_during_target_validation), patch(
        'apps.api_testing.utils.guarded_request',
    ) as transport:
        outcome = execute_api_case_execution.run(execution.pk)
    execution.refresh_from_db()
    assert outcome['status'] == execution.status == 'CANCELLED', outcome
    assert execution.failed_steps == 0
    assert execution.request_acceptance_count == 0
    transport.assert_not_called()


@pytest.mark.parametrize('exception_type', [RuntimeError, ApiCaseExecutionCancelled])
def test_durable_acceptance_scope_keeps_explicit_cooperative_cancellation(api_graph, exception_type):
    from apps.api_testing import utils

    prepared = False
    acceptor = Mock()

    def validated(url, **kwargs):
        nonlocal prepared
        prepared = True
        return url

    def check_cancelled():
        if prepared:
            raise exception_type('cancelled during request preparation')

    with utils.request_acceptance_scope(acceptor), patch(
        'apps.api_testing.utils.validate_outbound_url', side_effect=validated,
    ), patch('apps.api_testing.utils.guarded_request') as transport:
        with pytest.raises(exception_type, match='cancelled during request preparation'):
            utils.execute_api_request(
                api_graph.request, None, api_graph.user, cancel_check=check_cancelled,
            )

    acceptor.assert_not_called()
    transport.assert_not_called()


def test_previously_accepted_request_may_start_after_cancel_but_later_steps_are_not_accepted(api_graph):
    from apps.api_testing import utils

    case = _create_case(api_graph, name='Accepted request case', step_count=2)
    execution = _execution(api_graph, case)
    cancel_returned = False
    original_accept = utils._accept_outbound_request

    def accept_then_cancel(cancel_check=None):
        nonlocal cancel_returned
        original_accept(cancel_check)
        if not cancel_returned:
            response = api_graph.client.post(
                f'/api/api-testing/case-executions/{execution.pk}/cancel/', {}, format='json',
            )
            assert response.status_code == 200
            assert response.data['status'] == 'CANCELLED'
            cancel_returned = True

    def send_after_cancel(**kwargs):
        assert cancel_returned
        return _response()

    with patch('apps.api_testing.utils.validate_outbound_url', side_effect=lambda value, **kwargs: value), patch(
        'apps.api_testing.utils._accept_outbound_request', side_effect=accept_then_cancel,
    ), patch('apps.api_testing.utils.guarded_request', side_effect=send_after_cancel) as transport:
        outcome = execute_api_case_execution.run(execution.pk)

    execution.refresh_from_db()
    assert cancel_returned is True
    assert outcome['status'] == execution.status == 'CANCELLED'
    assert execution.request_acceptance_count == 1
    assert execution.failed_steps == 0
    assert transport.call_count == 1


@pytest.mark.django_db(transaction=True)
def test_mysql_case_cancel_waits_for_committed_request_acceptance(api_graph):
    if connection.vendor != 'mysql':
        pytest.skip('SQLite does not implement select_for_update row locks')

    case = _create_case(api_graph, name='MySQL cancellation boundary')
    execution = _execution(api_graph, case, status='RUNNING')
    execution.worker_token = 'mysql-worker'
    execution.save(update_fields=['worker_token'])
    accepted = Event()
    release_acceptance = Event()
    cancel_finished = Event()
    results = {}
    errors = []

    def hold_acceptance_lock():
        close_old_connections()
        try:
            with transaction.atomic():
                _accept_api_case_request(execution.pk, 'mysql-worker')
                accepted.set()
                if not release_acceptance.wait(timeout=8):
                    raise TimeoutError('acceptance transaction was not released')
        except Exception as exc:
            errors.append(exc)
        finally:
            close_old_connections()

    def cancel_execution():
        close_old_connections()
        try:
            client = APIClient()
            client.force_authenticate(user=api_graph.user)
            results['response'] = client.post(
                f'/api/api-testing/case-executions/{execution.pk}/cancel/', {}, format='json',
            )
        except Exception as exc:
            errors.append(exc)
        finally:
            cancel_finished.set()
            close_old_connections()

    worker = Thread(target=hold_acceptance_lock)
    canceller = Thread(target=cancel_execution)
    worker.start()
    try:
        assert accepted.wait(timeout=8)
        canceller.start()
        assert not cancel_finished.wait(timeout=0.25)
    finally:
        release_acceptance.set()
        worker.join(timeout=12)
        if canceller.ident is not None:
            canceller.join(timeout=12)

    assert not worker.is_alive()
    assert not canceller.is_alive()
    assert not errors
    assert results['response'].status_code == 200
    execution.refresh_from_db()
    assert execution.status == 'CANCELLED'
    assert execution.request_acceptance_count == 1
    with pytest.raises(ApiCaseExecutionCancelled, match='cancelled'):
        _accept_api_case_request(execution.pk, 'mysql-worker')


@pytest.mark.django_db(transaction=True)
def test_mysql_suite_terminal_commit_blocks_claim_replacement_until_both_records_commit(api_graph):
    if connection.vendor != 'mysql':
        pytest.skip('SQLite does not implement select_for_update row locks')

    from apps.api_testing.tasks import _persist_suite_terminal

    suite = ApiSuite.objects.create(project=api_graph.project, name='MySQL terminal commit', created_by=api_graph.user)
    task = ScheduledTask.objects.create(
        name='MySQL terminal commit', task_type='TEST_SUITE', trigger_type='INTERVAL',
        interval_seconds=60, test_suite=suite, created_by=api_graph.user,
        next_run_time=timezone.now() - timedelta(seconds=1),
    )
    claim = claim_due_task(ScheduledTask, task.pk, due_field='next_run_time', lease_seconds=60)
    log = TaskExecutionLog.objects.create(task=task, status='RUNNING', start_time=timezone.now())
    execution = SuiteExecution.objects.create(
        test_suite=suite, status='COMPLETED', end_time=timezone.now(), executed_by=api_graph.user,
    )
    committed = Event()
    release_terminal = Event()
    replacement_finished = Event()
    results = {}
    errors = []

    def persist_terminal_while_holding_lock():
        close_old_connections()
        try:
            with transaction.atomic():
                _persist_suite_terminal(
                    task.pk, log.pk, claim.token, None, execution,
                    {'success': True, 'execution_id': execution.pk},
                )
                committed.set()
                if not release_terminal.wait(timeout=8):
                    raise TimeoutError('terminal transaction was not released')
        except Exception as exc:
            errors.append(exc)
        finally:
            close_old_connections()

    def replace_claim():
        close_old_connections()
        try:
            with transaction.atomic():
                results['prior_claim'] = ScheduledTask.objects.select_for_update().filter(pk=task.pk).values(
                    'scheduler_lease_token', 'scheduler_lease_expires_at',
                ).get()
                ScheduledTask.objects.filter(pk=task.pk).update(scheduler_lease_token='successor')
        except Exception as exc:
            errors.append(exc)
        finally:
            replacement_finished.set()
            close_old_connections()

    terminal_worker = Thread(target=persist_terminal_while_holding_lock)
    successor = Thread(target=replace_claim)
    terminal_worker.start()
    try:
        assert committed.wait(timeout=8)
        successor.start()
        assert not replacement_finished.wait(timeout=0.25)
    finally:
        release_terminal.set()
        terminal_worker.join(timeout=12)
        if successor.ident is not None:
            successor.join(timeout=12)

    assert not terminal_worker.is_alive()
    assert not successor.is_alive()
    assert not errors
    execution.refresh_from_db()
    log.refresh_from_db()
    assert execution.status == 'COMPLETED'
    assert log.status == 'COMPLETED'
    task.refresh_from_db()
    assert task.total_runs == task.successful_runs == 1
    assert task.failed_runs == 0
    assert results['prior_claim'] == {'scheduler_lease_token': '', 'scheduler_lease_expires_at': None}
    assert task.scheduler_lease_token == 'successor'


def test_suite_success_commits_task_stats_and_claim_clear_without_late_heartbeat_check(api_graph):
    from apps.api_testing.tasks import execute_scheduled_task

    suite = ApiSuite.objects.create(project=api_graph.project, name='Atomic suite success', created_by=api_graph.user)
    SuiteRequest.objects.create(test_suite=suite, request=api_graph.request)
    task = ScheduledTask.objects.create(
        name='Atomic suite success', task_type='TEST_SUITE', trigger_type='INTERVAL',
        interval_seconds=60, test_suite=suite, created_by=api_graph.user,
        next_run_time=timezone.now() - timedelta(seconds=1),
    )
    claim = claim_due_task(ScheduledTask, task.pk, due_field='next_run_time', lease_seconds=60)
    log = TaskExecutionLog.objects.create(task=task)

    class CommitAwareHeartbeat:
        def __init__(self, model, task_id, token, **kwargs):
            self.task_id = task_id
            self.token = token
            self.calls_after_clear = 0
            self.stopped = False

        def raise_if_lost(self):
            current = ScheduledTask.objects.get(pk=self.task_id)
            if current.scheduler_lease_token != self.token:
                self.calls_after_clear += 1
                raise ScheduleClaimLost('heartbeat checked after terminal claim clear')

        def start(self):
            self.raise_if_lost()
            return self

        def stop(self):
            self.stopped = True

    heartbeat = CommitAwareHeartbeat(ScheduledTask, task.pk, claim.token)
    with patch('apps.api_testing.tasks.ScheduleLeaseHeartbeat', return_value=heartbeat), patch(
        'apps.api_testing.utils.validate_outbound_url', side_effect=lambda value, **kwargs: value,
    ), patch('apps.api_testing.utils.guarded_request', return_value=_response()), patch(
        'apps.api_testing.views.ScheduledTaskViewSet._send_notification',
    ):
        receipt = execute_scheduled_task.run(task.pk, log.pk, claim.token, 60)

    execution = SuiteExecution.objects.get(test_suite=suite)
    log.refresh_from_db()
    task.refresh_from_db()
    assert receipt['success'] is True
    assert execution.status == log.status == 'COMPLETED'
    assert log.request_acceptance_count == 1
    assert task.total_runs == task.successful_runs == 1
    assert task.failed_runs == 0
    assert task.scheduler_lease_token == ''
    assert task.scheduler_lease_expires_at is None
    assert heartbeat.calls_after_clear == 0
    assert heartbeat.stopped is True


@pytest.mark.parametrize('exception_type', [RuntimeError, ScheduleClaimLost])
def test_suite_claim_loss_at_presend_boundary_does_not_become_an_unsent_failure(api_graph, exception_type):
    suite = ApiSuite.objects.create(project=api_graph.project, name='Pre-send cancellation', created_by=api_graph.user)
    SuiteRequest.objects.create(test_suite=suite, request=api_graph.request)
    prepared = False

    def validated(url, **kwargs):
        nonlocal prepared
        prepared = True
        return url

    def check_claim():
        if prepared:
            raise exception_type('claim lost during preparation')

    with patch('apps.api_testing.utils.validate_outbound_url', side_effect=validated), patch(
        'apps.api_testing.utils.guarded_request',
    ) as transport, pytest.raises(exception_type, match='claim lost during preparation'):
        execute_test_suite(suite, None, api_graph.user, cancel_check=check_claim)
    execution = SuiteExecution.objects.get(test_suite=suite)
    assert execution.status == 'CANCELLED'
    assert execution.failed_requests == 0
    assert execution.results == []
    transport.assert_not_called()


def test_lost_suite_claim_between_final_check_and_commit_cannot_complete_suite_or_log(api_graph):
    from apps.api_testing import utils
    from apps.api_testing.tasks import execute_scheduled_task

    suite = ApiSuite.objects.create(project=api_graph.project, name='Lease terminal race', created_by=api_graph.user)
    SuiteRequest.objects.create(test_suite=suite, request=api_graph.request, order=0)
    task = ScheduledTask.objects.create(
        name='Lease terminal race', task_type='TEST_SUITE', trigger_type='INTERVAL',
        interval_seconds=60, test_suite=suite, created_by=api_graph.user,
        next_run_time=timezone.now() - timedelta(seconds=1),
    )
    claim = claim_due_task(ScheduledTask, task.pk, due_field='next_run_time', lease_seconds=60)
    log = TaskExecutionLog.objects.create(task=task)
    original_persist = utils._persist_suite_terminal

    def replace_claim_before_commit(execution, outcome):
        ScheduledTask.objects.filter(pk=task.pk).update(scheduler_lease_token='successor')
        return original_persist(execution, outcome)

    with patch('apps.api_testing.utils.validate_outbound_url', side_effect=lambda value, **kwargs: value), patch(
        'apps.api_testing.utils.guarded_request', return_value=_response(),
    ), patch(
        'apps.api_testing.utils._persist_suite_terminal', side_effect=replace_claim_before_commit,
    ):
        receipt = execute_scheduled_task.run(task.pk, log.pk, claim.token, 60)

    execution = SuiteExecution.objects.get(test_suite=suite)
    log.refresh_from_db()
    task.refresh_from_db()
    assert receipt['claim_lost'] is True
    assert execution.status == 'CANCELLED'
    assert log.status == 'CANCELLED'
    assert log.request_acceptance_count == 1
    assert task.scheduler_lease_token == 'successor'


def test_duplicate_scheduled_worker_does_not_start_a_second_request(api_graph):
    from apps.api_testing.tasks import execute_scheduled_task

    task = ScheduledTask.objects.create(
        name='Duplicate scheduled request', task_type='API_REQUEST', trigger_type='INTERVAL',
        interval_seconds=60, api_request=api_graph.request, created_by=api_graph.user,
        next_run_time=timezone.now() - timedelta(seconds=1),
    )
    claim = claim_due_task(ScheduledTask, task.pk, due_field='next_run_time', lease_seconds=60)
    log = TaskExecutionLog.objects.create(task=task, status='RUNNING', start_time=timezone.now())

    with patch('apps.api_testing.utils.execute_api_request') as runner:
        receipt = execute_scheduled_task.run(task.pk, log.pk, claim.token, 60)

    log.refresh_from_db()
    assert receipt['duplicate'] is True
    assert log.status == 'RUNNING'
    assert log.request_acceptance_count == 0
    runner.assert_not_called()


def test_repeated_cancel_preserves_the_first_terminal_timestamp_and_counters(api_graph):
    case = _create_case(api_graph)
    execution = _execution(api_graph, case, status='RUNNING')
    url = f'/api/api-testing/case-executions/{execution.pk}/cancel/'
    first = api_graph.client.post(url, {}, format='json')
    second = api_graph.client.post(url, {}, format='json')
    assert first.status_code == second.status_code == 200
    assert first.data['end_time'] == second.data['end_time']
    execution = ApiCaseExecution.objects.get(pk=execution.pk)
    assert execution.status == 'CANCELLED'
    assert execution.failed_steps == execution.passed_steps == 0
