"""Regressions for suite settlement after another delivery settles its log."""
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from apps.api_testing import utils
from apps.api_testing.models import ScheduledTask, TaskExecutionLog
from apps.api_testing.models import TestExecution as SuiteExecution
from apps.api_testing.models import TestSuite as ApiSuite, TestSuiteRequest as SuiteRequest
from apps.api_testing.tasks import _persist_suite_terminal, execute_scheduled_task
from apps.api_testing.test_api_cases import _response
from apps.api_testing.test_review_api_lifecycle import api_graph
from apps.core.scheduler import claim_due_task


def scheduled_suite(graph, name):
    suite = ApiSuite.objects.create(project=graph.project, name=name, created_by=graph.user)
    SuiteRequest.objects.create(test_suite=suite, request=graph.request)
    task = ScheduledTask.objects.create(
        name=name, task_type='TEST_SUITE', trigger_type='INTERVAL',
        interval_seconds=60, test_suite=suite, created_by=graph.user,
        next_run_time=timezone.now() - timedelta(seconds=1),
        total_runs=7, successful_runs=4, failed_runs=3,
        last_result={'previous_run': True},
    )
    claim = claim_due_task(ScheduledTask, task.pk, due_field='next_run_time', lease_seconds=60)
    log = TaskExecutionLog.objects.create(task=task)
    return suite, task, claim, log


def assert_schedule_unchanged(task, *, token, expiry, next_run):
    task.refresh_from_db()
    assert (task.total_runs, task.successful_runs, task.failed_runs) == (7, 4, 3)
    assert task.last_result == {'previous_run': True}
    assert task.next_run_time == next_run
    assert task.scheduler_lease_token == token
    assert task.scheduler_lease_expires_at == expiry


@pytest.mark.parametrize('claim_change', ['expired', 'successor'])
def test_duplicate_settled_cancel_log_still_closes_original_suite(api_graph, claim_change):
    suite, task, claim, log = scheduled_suite(api_graph, f'Duplicate terminal {claim_change}')
    next_run = task.next_run_time
    terminal_log = {}
    expected_claim = {}
    persist = utils._persist_suite_terminal

    def duplicate_first(execution, outcome):
        updates = {'scheduler_lease_expires_at': timezone.now() - timedelta(seconds=1)}
        if claim_change == 'successor':
            updates = {'scheduler_lease_token': 'successor',
                       'scheduler_lease_expires_at': timezone.now() + timedelta(seconds=120)}
        ScheduledTask.objects.filter(pk=task.pk).update(**updates)
        expected_claim.update(ScheduledTask.objects.filter(pk=task.pk).values(
            'scheduler_lease_token', 'scheduler_lease_expires_at',
        ).get())
        duplicate = execute_scheduled_task.run(task.pk, log.pk, claim.token, 60)
        assert duplicate['claim_lost'] is True
        terminal_log.update(TaskExecutionLog.objects.filter(pk=log.pk).values(
            'status', 'end_time', 'result', 'error_message', 'request_acceptance_count',
        ).get())
        persist(execution, outcome)
        # A repeated finalizer must not rewrite settled history or count twice.
        return persist(execution, outcome)

    with patch('apps.api_testing.utils.validate_outbound_url', side_effect=lambda url, **kwargs: url), patch(
        'apps.api_testing.utils.guarded_request', return_value=_response(),
    ) as transport, patch('apps.api_testing.utils._persist_suite_terminal', side_effect=duplicate_first), patch(
        'apps.api_testing.views.ScheduledTaskViewSet._send_notification',
    ) as notify:
        receipt = execute_scheduled_task.run(task.pk, log.pk, claim.token, 60)

    execution = SuiteExecution.objects.get(test_suite=suite)
    assert receipt['success'] is False
    assert receipt['cancelled'] is True
    assert receipt['claim_lost'] is True
    assert execution.status == 'CANCELLED'
    assert execution.end_time == terminal_log['end_time']
    assert execution.passed_requests == 1
    assert len(execution.results) == 1
    assert TaskExecutionLog.objects.filter(pk=log.pk).values(*terminal_log).get() == terminal_log
    assert terminal_log['status'] == 'CANCELLED'
    assert terminal_log['request_acceptance_count'] == 1
    assert_schedule_unchanged(task, token=expected_claim['scheduler_lease_token'],
                              expiry=expected_claim['scheduler_lease_expires_at'], next_run=next_run)
    transport.assert_called_once()
    notify.assert_not_called()


@pytest.mark.parametrize('terminal_status', ['FAILED', 'COMPLETED'])
@pytest.mark.parametrize('replace_claim', [False, True])
def test_settled_log_controls_suite_receipt_and_notification(api_graph, terminal_status, replace_claim):
    suite, task, claim, log = scheduled_suite(api_graph, f'Already settled {terminal_status} {replace_claim}')
    next_run = task.next_run_time
    expected_claim = {'scheduler_lease_token': claim.token,
                      'scheduler_lease_expires_at': claim.expires_at}
    terminal_log = {}
    persist = utils._persist_suite_terminal

    def settle_log_before_suite(execution, outcome):
        settled_at = timezone.now()
        TaskExecutionLog.objects.filter(pk=log.pk).update(
            status=terminal_status, end_time=settled_at,
            result={'success': terminal_status == 'COMPLETED', 'settled_elsewhere': True},
            error_message='dispatch acknowledgement failed' if terminal_status == 'FAILED' else '',
        )
        terminal_log.update(TaskExecutionLog.objects.filter(pk=log.pk).values(
            'status', 'end_time', 'result', 'error_message', 'request_acceptance_count',
        ).get())
        if replace_claim:
            expected_claim.update(scheduler_lease_token='successor',
                                  scheduler_lease_expires_at=timezone.now() + timedelta(seconds=120))
            ScheduledTask.objects.filter(pk=task.pk).update(**expected_claim)
        return persist(execution, outcome)

    with patch('apps.api_testing.utils.validate_outbound_url', side_effect=lambda url, **kwargs: url), patch(
        'apps.api_testing.utils.guarded_request', return_value=_response(),
    ), patch('apps.api_testing.utils._persist_suite_terminal', side_effect=settle_log_before_suite), patch(
        'apps.api_testing.views.ScheduledTaskViewSet._send_notification',
    ) as notify:
        receipt = execute_scheduled_task.run(task.pk, log.pk, claim.token, 60)

    execution = SuiteExecution.objects.get(test_suite=suite)
    assert execution.status == terminal_status
    assert execution.end_time == terminal_log['end_time']
    assert TaskExecutionLog.objects.filter(pk=log.pk).values(*terminal_log).get() == terminal_log
    assert_schedule_unchanged(task, token=expected_claim['scheduler_lease_token'],
                              expiry=expected_claim['scheduler_lease_expires_at'], next_run=next_run)
    if replace_claim:
        assert receipt['success'] is False
        assert receipt['claim_lost'] is True
        notify.assert_not_called()
    else:
        assert receipt['success'] is (terminal_status == 'COMPLETED')
        assert notify.call_args.kwargs['success'] is (terminal_status == 'COMPLETED')


@pytest.mark.parametrize('existing_status', ['COMPLETED', 'FAILED', 'CANCELLED'])
def test_terminal_suite_history_is_not_overwritten(api_graph, existing_status):
    suite, task, claim, log = scheduled_suite(api_graph, f'Preserve {existing_status}')
    next_run = task.next_run_time
    existing_end = timezone.now() - timedelta(seconds=10)
    execution = SuiteExecution.objects.create(
        test_suite=suite, status=existing_status, start_time=existing_end - timedelta(seconds=1),
        end_time=existing_end, results={'historical': True}, executed_by=api_graph.user,
    )
    log.status = 'CANCELLED'
    log.end_time = timezone.now()
    log.save(update_fields=['status', 'end_time'])
    successor_expiry = timezone.now() + timedelta(seconds=120)
    ScheduledTask.objects.filter(pk=task.pk).update(
        scheduler_lease_token='successor', scheduler_lease_expires_at=successor_expiry,
    )
    execution.status = 'RUNNING'
    execution.results = {'late_worker': True}
    owns_claim = _persist_suite_terminal(task.pk, log.pk, claim.token, None, execution, {'success': True})

    execution.refresh_from_db()
    assert owns_claim is False
    assert execution.status == existing_status
    assert execution.end_time == existing_end
    assert execution.results == {'historical': True}
    assert_schedule_unchanged(task, token='successor', expiry=successor_expiry, next_run=next_run)


def test_single_request_receipt_uses_the_already_failed_log(api_graph):
    _suite, task, claim, log = scheduled_suite(api_graph, 'Single request settled elsewhere')
    next_run = task.next_run_time
    ScheduledTask.objects.filter(pk=task.pk).update(
        task_type='API_REQUEST', api_request=api_graph.request, test_suite=None,
    )

    def failed_log_before_response(**kwargs):
        TaskExecutionLog.objects.filter(pk=log.pk).update(
            status='FAILED', end_time=timezone.now(),
            result={'success': False, 'settled_elsewhere': True},
            error_message='dispatch acknowledgement failed',
        )
        return _response()

    with patch('apps.api_testing.utils.validate_outbound_url', side_effect=lambda url, **kwargs: url), patch(
        'apps.api_testing.utils.guarded_request', side_effect=failed_log_before_response,
    ), patch('apps.api_testing.views.ScheduledTaskViewSet._send_notification') as notify:
        receipt = execute_scheduled_task.run(task.pk, log.pk, claim.token, 60)

    log.refresh_from_db()
    assert log.status == 'FAILED'
    assert log.result == {'success': False, 'settled_elsewhere': True}
    assert log.request_acceptance_count == 1
    assert receipt['success'] is False
    notify.assert_called_once()
    assert notify.call_args.kwargs['success'] is False
    assert_schedule_unchanged(task, token=claim.token, expiry=claim.expires_at, next_run=next_run)


def test_legacy_terminal_log_without_end_time_still_closes_running_suite(api_graph):
    suite, task, claim, log = scheduled_suite(api_graph, 'Legacy terminal timestamp')
    execution = SuiteExecution.objects.create(
        test_suite=suite, status='RUNNING', executed_by=api_graph.user,
    )
    log.status = 'CANCELLED'
    log.save(update_fields=['status'])
    _persist_suite_terminal(task.pk, log.pk, claim.token, None, execution, {'success': True})

    execution.refresh_from_db()
    log.refresh_from_db()
    assert execution.status == 'CANCELLED'
    assert execution.end_time is not None
    assert log.end_time is None
