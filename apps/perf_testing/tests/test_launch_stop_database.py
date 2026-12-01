"""Real isolated DB persistence with mocked process handles; never signal a process."""
import os
from unittest.mock import Mock

from django.contrib.auth import get_user_model
import pytest

from apps.perf_testing.models import PerfExecution, PerfProject, PerfScenario
from apps.perf_testing.services import executor

pytestmark = pytest.mark.django_db

@pytest.fixture
def stopped_scope(monkeypatch):
    user = get_user_model().objects.create_user(username='stop-database-fixture')
    project = PerfProject.objects.create(name='Stop database fixture', owner=user)
    scenario = PerfScenario.objects.create(project=project, name='No load is run', created_by=user)
    execution = PerfExecution.objects.create(
        project=project, scenario=scenario, execution_no='STOP-DB-FIXTURE',
        worker_host='fixture-host', process_pid=480701, status='RUNNING', executed_by=user,
    )
    process = Mock()
    process.children.return_value = []
    push = Mock()
    monkeypatch.setattr(executor, '_hostname', lambda: 'fixture-host')
    monkeypatch.setattr(executor, '_get_owned_worker_process', lambda _execution: (process, 'owned'))
    monkeypatch.setattr(executor, '_owned_worker_process_group', lambda _process: (480701, None), raising=False)
    monkeypatch.setattr(executor, '_signal_owned_process_group', lambda _pgid, force=False: True, raising=False)
    monkeypatch.setattr(executor, '_process_group_is_empty', lambda _pgid: (True, None), raising=False)
    monkeypatch.setattr(executor, 'push_update', push)
    return execution, process, push

def test_confirmed_force_stop_persists_terminal_and_publishes_after_exit(stopped_scope, monkeypatch):
    execution, process, push = stopped_scope
    monkeypatch.setattr(executor, '_wait_for_process_group_exit',
                        lambda _pgid, _timeout: (True, None), raising=False)
    ok, _message = executor.stop_execution(execution, graceful=False)
    execution.refresh_from_db()
    assert ok is True
    assert execution.status == 'STOPPED'
    assert execution.end_time is not None
    process.children.assert_not_called()
    assert push.call_args.args[1]['status'] == 'STOPPED'
    assert push.call_args.args[1]['finished'] is True

def test_unconfirmed_force_stop_keeps_active_stopping_state(stopped_scope, monkeypatch):
    execution, process, push = stopped_scope
    monkeypatch.setattr(executor, '_wait_for_process_group_exit',
                        lambda _pgid, _timeout: (False, None), raising=False)
    ok, _message = executor.stop_execution(execution, graceful=False)
    execution.refresh_from_db()
    assert ok is False
    assert execution.status == 'STOPPING'
    assert execution.end_time is None
    process.children.assert_not_called()
    push.assert_not_called()

def test_pid_change_before_confirmation_cannot_finalize_a_replacement(stopped_scope, monkeypatch):
    execution, _process, push = stopped_scope
    def exit_and_replace(_pgid, _timeout):
        PerfExecution.objects.filter(pk=execution.pk).update(process_pid=480702)
        return True, None
    monkeypatch.setattr(executor, '_wait_for_process_group_exit', exit_and_replace, raising=False)
    ok, _message = executor.stop_execution(execution, graceful=False)
    execution.refresh_from_db()
    assert ok is False
    assert execution.process_pid == 480702
    assert execution.status == 'STOPPING'
    assert execution.end_time is None
    push.assert_not_called()

def test_retry_with_exited_worker_refuses_to_signal_an_unverified_group(stopped_scope, monkeypatch):
    execution, _process, push = stopped_scope
    monkeypatch.setattr(executor, '_get_owned_worker_process', lambda _execution: (None, 'exited'))
    monkeypatch.setattr(executor, '_process_group_is_empty', lambda _pgid: (False, None))
    signal_group = Mock(return_value=True)
    monkeypatch.setattr(executor, '_signal_owned_process_group', signal_group)

    ok, _message = executor.stop_execution(execution, graceful=True)
    execution.refresh_from_db()

    assert ok is False
    assert execution.status == 'STOPPING'
    assert execution.end_time is None
    signal_group.assert_not_called()
    push.assert_not_called()


def test_no_pid_launch_gap_is_fenced_until_pid_is_persisted(stopped_scope, monkeypatch):
    execution, _process, push = stopped_scope
    PerfExecution.objects.filter(pk=execution.pk).update(status='PENDING', process_pid=None)
    execution.refresh_from_db()
    launched = Mock(pid=480702)
    stop_result = {}

    def pause_after_popen(*_args, **_kwargs):
        # Popen has created the worker, but spawn_execution has not saved its PID.
        stop_result['value'] = executor.stop_execution(execution, graceful=False)
        return launched

    monkeypatch.setattr(executor.subprocess, 'Popen', pause_after_popen)
    executor.spawn_execution(execution)
    execution.refresh_from_db()

    assert stop_result['value'][0] is False
    assert execution.status == 'STOPPING'
    assert execution.process_pid == launched.pid
    assert executor._current_worker_queryset(execution, ['PENDING', 'PREPARING']).update(
        status='PREPARING') == 0
    assert push.call_count == 0

    monkeypatch.setattr(executor, '_wait_for_process_group_exit',
                        lambda _pgid, _timeout: (True, None), raising=False)
    ok, _message = executor.stop_execution(execution, graceful=False)
    execution.refresh_from_db()
    assert ok is True
    assert execution.status == 'STOPPED'
    assert push.call_args.args[1]['status'] == 'STOPPED'


def test_late_worker_failure_cannot_overwrite_an_already_stopped_execution(stopped_scope):
    execution, _process, push = stopped_scope
    PerfExecution.objects.filter(pk=execution.pk).update(status='STOPPED', process_pid=os.getpid())
    execution.refresh_from_db()
    changed = executor._finalize_orphan(execution, 'FAILED', 'late offline callback')
    execution.refresh_from_db()
    assert changed is False
    assert execution.status == 'STOPPED'
    assert 'late offline callback' not in execution.error_message
    push.assert_not_called()
