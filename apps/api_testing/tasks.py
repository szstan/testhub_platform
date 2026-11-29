"""Durable Celery worker for API scheduled tasks."""

from __future__ import annotations

import logging

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from apps.core.cancellation import execution_cancellation_scope
from apps.core.scheduler import ScheduleClaimLost, ScheduleLeaseHeartbeat, clear_claim, load_claimed_task

logger = logging.getLogger(__name__)


def _load_task(task_id, scheduler_lease_token=''):
    from .models import ScheduledTask

    if scheduler_lease_token:
        return load_claimed_task(
            ScheduledTask,
            task_id,
            scheduler_lease_token,
            require_active=True,
        )
    return ScheduledTask.objects.select_related(
        'test_suite', 'api_request', 'environment', 'created_by'
    ).get(pk=task_id)


def _schedule_claim_matches(task, token):
    if token:
        return bool(
            task.status == 'ACTIVE'
            and task.scheduler_lease_token == token
            and task.scheduler_lease_expires_at is not None
            and task.scheduler_lease_expires_at > timezone.now()
        )
    return not task.scheduler_lease_token


def _lock_schedule_owner(task_id, token):
    from .models import ScheduledTask

    task = ScheduledTask.objects.select_for_update().filter(pk=task_id).first()
    if task is None or not _schedule_claim_matches(task, token):
        raise ScheduleClaimLost('scheduled task claim was lost')
    return task


def _accept_scheduled_request(task_id, execution_log_id, token, heartbeat=None):
    from .models import TaskExecutionLog

    with transaction.atomic():
        if heartbeat is not None:
            heartbeat.raise_if_lost()
        _lock_schedule_owner(task_id, token)
        if heartbeat is not None:
            heartbeat.raise_if_lost()
        log = TaskExecutionLog.objects.select_for_update().filter(
            pk=execution_log_id, task_id=task_id,
        ).first()
        if log is None or log.status != 'RUNNING':
            raise ScheduleClaimLost('scheduled execution log is no longer owned')
        log.request_acceptance_count += 1
        log.save(update_fields=['request_acceptance_count'])


def _finish_task_locked(task, *, scheduler_lease_token, success, result=None, error_message=''):
    task.total_runs += 1
    if success:
        task.successful_runs += 1
    else:
        task.failed_runs += 1
    task.last_run_time = timezone.now()
    task.last_result = result or {}
    task.error_message = str(error_message or '')[:4000]
    task.next_run_time = task.calculate_next_run()
    fields = [
        'total_runs', 'successful_runs', 'failed_runs', 'last_run_time',
        'last_result', 'error_message', 'next_run_time', 'updated_at',
    ]
    if scheduler_lease_token:
        clear_claim(task, token=scheduler_lease_token)
        fields.extend(['scheduler_lease_token', 'scheduler_lease_expires_at'])
    task.save(update_fields=fields)
    return task


def _reconcile_terminal_suite(execution, log):
    """Close this run without rewriting a terminal log or a completed suite."""
    current = type(execution).objects.select_for_update().only(
        'status', 'end_time',
    ).filter(pk=execution.pk).first()
    if current is None:
        return
    if current.status not in {'PENDING', 'RUNNING'}:
        execution.status = current.status
        execution.end_time = current.end_time
        return
    execution.status = log.status
    execution.end_time = log.end_time or execution.end_time or timezone.now()
    execution.save(update_fields=[
        'status', 'end_time', 'total_requests', 'passed_requests', 'failed_requests', 'results',
    ])


def _persist_scheduled_terminal(
    task_id, execution_log_id, token, *, status, result, error_message='', heartbeat=None,
    suite_execution=None, force_cancel=False,
):
    from .models import ScheduledTask, TaskExecutionLog

    with transaction.atomic():
        task = ScheduledTask.objects.select_for_update().filter(pk=task_id).first()
        owns_claim = task is not None and _schedule_claim_matches(task, token)
        if heartbeat is not None:
            try:
                heartbeat.raise_if_lost()
            except ScheduleClaimLost:
                owns_claim = False
        log = TaskExecutionLog.objects.select_for_update().filter(
            pk=execution_log_id, task_id=task_id,
        ).first()
        if log is None:
            raise RuntimeError('scheduled execution log does not exist')
        if log.status not in {'PENDING', 'RUNNING'}:
            if suite_execution is not None:
                _reconcile_terminal_suite(suite_execution, log)
            return owns_claim, log

        if force_cancel or not owns_claim:
            status = 'CANCELLED'
            result = {'success': False, 'cancelled': True, 'error': 'scheduler lease lost; execution cancelled'}
            error_message = 'scheduler lease lost; execution cancelled'
            if suite_execution is not None:
                suite_execution.status = 'CANCELLED'
                suite_execution.end_time = suite_execution.end_time or timezone.now()
                result = {
                    **result,
                    'execution_id': suite_execution.pk,
                    'passed_count': suite_execution.passed_requests,
                    'failed_count': suite_execution.failed_requests,
                    'total_count': suite_execution.total_requests,
                    'results': suite_execution.results,
                }
        else:
            error_message = str(
                error_message or (result or {}).get('error')
                or ('scheduled task returned failure' if status == 'FAILED' else '')
            )[:4000]

        log.status = status
        log.end_time = suite_execution.end_time if suite_execution is not None else timezone.now()
        log.result = result or {}
        log.error_message = str(error_message or '')[:4000]
        if suite_execution is not None:
            suite_execution.save()
        log.save(update_fields=['status', 'end_time', 'duration', 'result', 'error_message'])

        if owns_claim and not force_cancel:
            _finish_task_locked(
                task,
                scheduler_lease_token=token,
                success=(status == 'COMPLETED' and bool((result or {}).get('success'))),
                result=result,
                error_message=log.error_message,
            )
        return owns_claim and not force_cancel, log


def _settle_task_log(task_id, execution_log_id, token, *, status, result, error_message='', heartbeat=None,
                     force_cancel=False):
    return _persist_scheduled_terminal(
        task_id, execution_log_id, token,
        status=status,
        result=result,
        error_message=error_message,
        heartbeat=heartbeat,
        force_cancel=force_cancel,
    )


def _persist_suite_terminal(task_id, execution_log_id, token, heartbeat, execution, outcome):
    status = {
        'COMPLETED': 'COMPLETED', 'FAILED': 'FAILED', 'CANCELLED': 'CANCELLED',
    }.get(execution.status, 'FAILED')
    owns_claim, log = _persist_scheduled_terminal(
        task_id, execution_log_id, token,
        status=status,
        result=outcome,
        error_message=outcome.get('error', ''),
        heartbeat=heartbeat,
        suite_execution=execution,
    )
    outcome['success'] = log.status == 'COMPLETED'
    if log.status == 'CANCELLED':
        outcome['cancelled'] = True
        outcome['error'] = log.error_message or 'scheduler lease lost; execution cancelled'
    elif log.status == 'FAILED':
        outcome['cancelled'] = False
        outcome['error'] = log.error_message or outcome.get('error') or 'scheduled task returned failure'
    else:
        outcome.pop('cancelled', None)
        outcome.pop('error', None)
    return owns_claim


def _finish_task(task_id, *, scheduler_lease_token, success, result=None, error_message=''):
    from .models import ScheduledTask

    with transaction.atomic():
        task = ScheduledTask.objects.select_for_update().get(pk=task_id)
        if scheduler_lease_token:
            # Re-check the fencing token while holding the update lock. A
            # late worker must never overwrite a reclaimed schedule.
            task = load_claimed_task(
                ScheduledTask,
                task_id,
                scheduler_lease_token,
                require_active=True,
            )
        elif task.scheduler_lease_token:
            raise ScheduleClaimLost('scheduled task is owned by another worker')
        return _finish_task_locked(
            task,
            scheduler_lease_token=scheduler_lease_token,
            success=success,
            result=result,
            error_message=error_message,
        )


@shared_task(bind=True, ignore_result=False)
def execute_scheduled_task(self, task_id, execution_log_id, scheduler_lease_token='', lease_seconds=300):
    """Execute one API scheduled task outside the web/scheduler process."""

    from .models import ScheduledTask, TaskExecutionLog
    from .utils import (
        execute_api_request, execute_test_suite, request_acceptance_scope,
        suite_terminal_commit_scope,
    )

    log = TaskExecutionLog.objects.select_related('task').get(pk=execution_log_id)
    task = None
    heartbeat = None
    suite_terminal = {'committed': False, 'owns_claim': False}

    def stop_heartbeat():
        nonlocal heartbeat
        if heartbeat is not None:
            heartbeat.stop()
            heartbeat = None

    try:
        task = _load_task(task_id, scheduler_lease_token)
        if scheduler_lease_token:
            heartbeat = ScheduleLeaseHeartbeat(
                ScheduledTask,
                task_id,
                scheduler_lease_token,
                lease_seconds=lease_seconds,
            ).start()
        with execution_cancellation_scope(
            heartbeat.raise_if_lost if heartbeat is not None else None
        ) as cancellation:
            cancellation.raise_if_cancelled()
            with transaction.atomic():
                _lock_schedule_owner(task_id, scheduler_lease_token)
                log = TaskExecutionLog.objects.select_for_update().filter(
                    pk=execution_log_id, task_id=task_id,
                ).first()
                if log is None:
                    raise RuntimeError('scheduled execution log does not exist')
                if log.status != 'PENDING':
                    return {
                        'task_id': task_id,
                        'execution_log_id': log.pk,
                        'success': False,
                        'duplicate': True,
                        'status': log.status,
                    }
                log.status = 'RUNNING'
                log.start_time = timezone.now()
                log.save(update_fields=['status', 'start_time'])

            accept_request = lambda: _accept_scheduled_request(
                task_id, execution_log_id, scheduler_lease_token, heartbeat,
            )
            with request_acceptance_scope(accept_request):
                if task.task_type == 'TEST_SUITE':
                    if not task.test_suite:
                        raise ValueError('scheduled task has no test suite')

                    def terminal_commit(execution, outcome):
                        suite_terminal['owns_claim'] = _persist_suite_terminal(
                            task_id, execution_log_id, scheduler_lease_token, heartbeat,
                            execution, outcome,
                        )
                        suite_terminal['committed'] = True

                    with suite_terminal_commit_scope(terminal_commit):
                        result = execute_test_suite(
                            task.test_suite, task.environment, task.created_by,
                            cancel_check=cancellation.raise_if_cancelled,
                        )
                    if suite_terminal['committed']:
                        stop_heartbeat()
                        log.refresh_from_db()
                        if log.status == 'CANCELLED' or not suite_terminal['owns_claim']:
                            return {
                                'task_id': task_id,
                                'execution_log_id': log.pk,
                                'success': False,
                                'cancelled': log.status == 'CANCELLED',
                                'claim_lost': not suite_terminal['owns_claim'],
                            }
                elif task.task_type == 'API_REQUEST':
                    if not task.api_request:
                        raise ValueError('scheduled task has no API request')
                    result = execute_api_request(
                        task.api_request, task.environment, task.created_by,
                        cancel_check=cancellation.raise_if_cancelled,
                    )
                else:
                    raise ValueError(f'unknown scheduled task type: {task.task_type}')

        if task.task_type == 'TEST_SUITE' and suite_terminal['committed']:
            owns_claim = suite_terminal['owns_claim']
        else:
            success = bool(result and result.get('success', False))
            owns_claim, log = _settle_task_log(
                task_id,
                execution_log_id,
                scheduler_lease_token,
                status='COMPLETED' if success else 'FAILED',
                result=result or {},
                error_message='' if success else str((result or {}).get('error') or 'scheduled task returned failure'),
                heartbeat=heartbeat,
            )
            stop_heartbeat()
            if log.status == 'CANCELLED' or not owns_claim:
                return {
                    'task_id': task_id,
                    'execution_log_id': log.pk,
                    'success': False,
                    'cancelled': True,
                    'claim_lost': not owns_claim,
                }

        success = log.status == 'COMPLETED'
        if log.status not in {'COMPLETED', 'FAILED'}:
            return {
                'task_id': task_id,
                'execution_log_id': log.pk,
                'success': False,
                'duplicate': True,
                'status': log.status,
            }
        from .views import ScheduledTaskViewSet
        ScheduledTaskViewSet()._send_notification(task, log, success=success)
        return {'task_id': task_id, 'execution_log_id': log.pk, 'success': success}
    except ScheduleClaimLost:
        logger.warning('API scheduled task claim lost: task_id=%s', task_id)
        stop_heartbeat()
        _, log = _settle_task_log(
            task_id,
            execution_log_id,
            scheduler_lease_token,
            status='CANCELLED',
            result={'success': False, 'cancelled': True},
            error_message='scheduler lease lost; execution cancelled',
            force_cancel=True,
        )
        return {'task_id': task_id, 'execution_log_id': log.pk, 'success': False, 'claim_lost': True}
    except Exception as exc:  # noqa: BLE001 - durable log and task state are authoritative
        logger.exception('API scheduled task failed: task_id=%s', task_id)
        if log.status in {'COMPLETED', 'FAILED', 'CANCELLED'}:
            stop_heartbeat()
            return {'task_id': task_id, 'execution_log_id': log.pk, 'success': log.status == 'COMPLETED'}
        owns_claim, log = _settle_task_log(
            task_id,
            execution_log_id,
            scheduler_lease_token,
            status='FAILED',
            result={'success': False, 'error': str(exc)[:4000]},
            error_message=str(exc)[:4000],
            heartbeat=heartbeat,
        )
        stop_heartbeat()
        if owns_claim and log.status == 'FAILED' and task is not None:
            try:
                from .views import ScheduledTaskViewSet
                ScheduledTaskViewSet()._send_notification(task, log, success=False)
            except Exception:  # noqa: BLE001 - notification cannot hide execution failure
                logger.exception('API scheduled task failure notification failed: task_id=%s', task_id)
        return {
            'task_id': task_id,
            'execution_log_id': log.pk,
            'success': False,
            'claim_lost': not owns_claim,
        }
    finally:
        stop_heartbeat()



from .case_tasks import execute_api_case_execution

__all__ = ['execute_scheduled_task', 'execute_api_case_execution']
