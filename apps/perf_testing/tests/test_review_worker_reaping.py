"""No-load regressions for parent-owned performance worker reaping."""
import threading
from unittest import mock

import pytest

from apps.perf_testing.services import executor


class FakeExecution:
    def __init__(self):
        self.id = 701
        self.pk = 701
        self.execution_no = 'PERF-REAP-701'
        self.process_pid = None
        self.heartbeat_at = None
        self.status = 'PENDING'
        self.error_message = ''
        self.end_time = None
        self.saved_fields = []

    def save(self, update_fields=None):
        self.saved_fields.append(tuple(update_fields or ()))


class FakePopen:
    def __init__(self, pid, wait):
        self.pid = pid
        self.wait = mock.Mock(side_effect=wait)
        self.poll = mock.Mock(return_value=None)


def _spawn(tmp_path, process):
    execution = FakeExecution()
    with mock.patch.object(executor, 'abs_artifact_dir', return_value=str(tmp_path)), \
            mock.patch.object(executor.subprocess, 'Popen', return_value=process):
        result = executor.spawn_execution(execution)
    assert result is execution
    return execution


def test_spawn_returns_while_owned_waiter_waits_for_worker_exit(tmp_path):
    wait_started = threading.Event()
    allow_exit = threading.Event()
    wait_finished = threading.Event()

    def wait_for_exit():
        wait_started.set()
        assert allow_exit.wait(2)
        wait_finished.set()
        return 0

    process = FakePopen(480701, wait_for_exit)
    try:
        execution = _spawn(tmp_path, process)
        assert execution.process_pid == process.pid
        assert wait_started.wait(1), 'spawn must start a parent-owned waiter'
        assert not wait_finished.is_set(), 'spawn must not wait for the child to exit'
    finally:
        allow_exit.set()
    assert wait_finished.wait(1)


def test_worker_that_exits_early_is_waited_and_reaped(tmp_path):
    wait_finished = threading.Event()

    def exited_worker():
        wait_finished.set()
        return 0

    process = FakePopen(480702, exited_worker)
    _spawn(tmp_path, process)

    assert wait_finished.wait(1), 'an already-exited worker still needs an explicit wait'
    process.wait.assert_called_once_with()


def test_waiter_retries_after_wait_exception(tmp_path):
    attempts = []
    wait_finished = threading.Event()

    def wait_once_raises():
        attempts.append(None)
        if len(attempts) == 1:
            raise OSError('transient wait failure')
        wait_finished.set()
        return 0

    process = FakePopen(480703, wait_once_raises)
    _spawn(tmp_path, process)

    assert wait_finished.wait(2), 'a transient waiter exception must not abandon the Popen'
    assert len(attempts) == 2


def test_waiter_startup_retries_without_failing_spawn(tmp_path):
    from threading import Thread as RealThread

    starts = []
    wait_finished = threading.Event()
    process = FakePopen(480704, lambda: wait_finished.set() or 0)

    def thread_factory(*args, **kwargs):
        starts.append(None)
        if len(starts) == 1:
            raise RuntimeError('transient thread construction failure')
        return RealThread(*args, **kwargs)

    with mock.patch.object(executor.threading, 'Thread', side_effect=thread_factory):
        execution = _spawn(tmp_path, process)

    assert execution.process_pid == process.pid
    assert len(starts) >= 2
    assert wait_finished.wait(1), 'a retry must arrange a waiter for the launched worker'


def test_each_worker_has_an_independent_waiter(tmp_path):
    first_started = threading.Event()
    release_first = threading.Event()
    first_finished = threading.Event()
    second_finished = threading.Event()

    def wait_for_long_worker():
        first_started.set()
        assert release_first.wait(2)
        first_finished.set()
        return 0

    first = FakePopen(480705, wait_for_long_worker)
    second = FakePopen(480706, lambda: second_finished.set() or 0)

    try:
        _spawn(tmp_path, first)
        assert first_started.wait(1)
        _spawn(tmp_path, second)
        assert second_finished.wait(1), 'a long-lived worker must not serialize another wait'
        assert not first_finished.is_set()
    finally:
        release_first.set()
    assert first_finished.wait(1)


def test_unavailable_waiter_keeps_handle_for_nonblocking_reaping(tmp_path):
    from threading import Thread as RealThread

    starts = []
    exit_now = threading.Event()
    reaped = threading.Event()
    process = FakePopen(480707, mock.Mock(side_effect=AssertionError('waiter must not start')))

    def poll_until_exit():
        if exit_now.is_set():
            reaped.set()
            return 0
        return None

    process.poll.side_effect = poll_until_exit
    failed_start = mock.Mock()
    failed_start.start.side_effect = RuntimeError('waiter startup unavailable')

    def thread_factory(*args, **kwargs):
        starts.append(kwargs.get('name'))
        if kwargs.get('name') != 'perf-worker-reaper-fallback':
            return failed_start
        return RealThread(*args, **kwargs)

    with mock.patch.object(executor.threading, 'Thread', side_effect=thread_factory):
        execution = _spawn(tmp_path, process)
        exit_now.set()

    assert execution.process_pid == process.pid
    assert len(starts) >= 3
    assert reaped.wait(1), 'the fallback must poll and reap without blocking launch'
    process.wait.assert_not_called()


def test_spawn_refuses_child_when_reaper_monitor_cannot_start(tmp_path):
    process = FakePopen(480708, lambda: 0)
    execution = FakeExecution()
    try:
        with mock.patch.object(executor, '_WORKER_REAPER_MONITOR', None), \
                mock.patch.object(executor.threading, 'Thread', side_effect=RuntimeError('no threads')), \
                mock.patch.object(executor, 'abs_artifact_dir', return_value=str(tmp_path)), \
                mock.patch.object(executor.subprocess, 'Popen', return_value=process) as popen:
            with pytest.raises(RuntimeError, match='回收'):
                executor.spawn_execution(execution)
            popen.assert_not_called()
        assert execution.status == 'FAILED'
        assert execution.saved_fields[-1] == ('status', 'error_message', 'end_time')
    finally:
        with executor._WORKER_REAPER_LOCK:
            executor._WORKER_REAPER_PROCESSES.pop(process, None)


def test_monitor_retry_precedes_spawn_and_reaps_without_a_later_spawn(tmp_path):
    from threading import Thread as RealThread

    starts = []
    exit_now = threading.Event()
    reaped = threading.Event()
    process = FakePopen(480709, mock.Mock(side_effect=AssertionError('waiter must not start')))
    process.poll.side_effect = lambda: (reaped.set() or 0) if exit_now.is_set() else None

    def thread_factory(*args, **kwargs):
        name = kwargs.get('name')
        starts.append(name)
        if name != 'perf-worker-reaper-fallback' or starts.count(name) == 1:
            raise RuntimeError('initial monitor and all waiter starts fail')
        return RealThread(*args, **kwargs)

    def launch_child(*args, **kwargs):
        assert executor._WORKER_REAPER_MONITOR is not None, 'reaper must exist before Popen'
        assert executor._WORKER_REAPER_MONITOR.is_alive(), 'reaper must be running before Popen'
        return process

    with mock.patch.object(executor, '_WORKER_REAPER_MONITOR', None), \
            mock.patch.object(executor.threading, 'Thread', side_effect=thread_factory), \
            mock.patch.object(executor, 'abs_artifact_dir', return_value=str(tmp_path)), \
            mock.patch.object(executor.subprocess, 'Popen', side_effect=launch_child) as popen:
        execution = executor.spawn_execution(FakeExecution())
        exit_now.set()
        assert reaped.wait(1), 'initial monitor failure must recover without another spawn'
        popen.assert_called_once()
    assert execution.process_pid == process.pid
    assert starts.count('perf-worker-reaper-fallback') >= 2
    process.wait.assert_not_called()


def test_popen_error_keeps_existing_failed_execution_behavior(tmp_path):
    execution = FakeExecution()
    with mock.patch.object(executor, 'abs_artifact_dir', return_value=str(tmp_path)), \
            mock.patch.object(executor.subprocess, 'Popen', side_effect=OSError('cannot launch')) as popen:
        with pytest.raises(OSError, match='cannot launch'):
            executor.spawn_execution(execution)

    popen.assert_called_once()
    assert execution.status == 'FAILED'
    assert 'cannot launch' in execution.error_message
    assert execution.saved_fields[-1] == ('status', 'error_message', 'end_time')
