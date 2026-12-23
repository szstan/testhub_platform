import sys
import types
import unittest
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest import mock

from django.apps import apps
from django.conf import settings

if not settings.configured:
    settings.configure(
        SECRET_KEY='perf-tests-only-not-a-credential',
        INSTALLED_APPS=[],
        DATABASES={'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}},
        USE_TZ=True,
        BASE_DIR=Path.cwd(),
        MEDIA_ROOT=str(Path.cwd() / '.test-media'),
        PERF_LOAD_GEN_CPU_WARN=90,
    )

import django

if not apps.ready:
    django.setup()

import psutil


class FakeExecution:
    FINAL_STATUSES = ['COMPLETED', 'FAILED', 'STOPPED', 'TIMEOUT']
    ACTIVE_STATUSES = ['PENDING', 'PREPARING', 'RUNNING', 'STOPPING']
    objects = mock.Mock()

    def __init__(self):
        self.pk = 701
        self.id = 701
        self.execution_no = 'PERF-TEST-701'
        self.status = 'RUNNING'
        self.process_pid = 480701
        self.worker_host = 'owned-worker'
        self.start_time = None
        self.error_message = ''
        self.duration = None
        self.sla_result = 'NOT_EVALUATED'

    def refresh_from_db(self, **_kwargs):
        return None

    def save(self, update_fields=None):
        return None


from apps.perf_testing.services import executor


def _manager_filter(execution, events):
    def filter(**criteria):
        def update(**values):
            if 'pk' in criteria and criteria['pk'] != execution.pk:
                return 0
            if 'process_pid' in criteria and criteria['process_pid'] != execution.process_pid:
                return 0
            if 'process_pid__isnull' in criteria and (execution.process_pid is None) != criteria['process_pid__isnull']:
                return 0
            if 'status' in criteria and criteria['status'] != execution.status:
                return 0
            if 'status__in' in criteria and execution.status not in criteria['status__in']:
                return 0
            for name, value in values.items():
                setattr(execution, name, value)
            events.append(('update', dict(criteria), dict(values)))
            return 1
        return mock.Mock(update=update)
    return filter


def _worker(execution_id=701, alive=(True, False)):
    process = mock.Mock()
    process.pid = 480701
    process.cmdline.return_value = [
        sys.executable, str(Path(settings.BASE_DIR) / 'manage.py'), 'run_perf_execution', str(execution_id),
    ]
    process.status.return_value = psutil.STATUS_RUNNING
    process.create_time.return_value = 123456.0
    checks = iter(alive)
    process.is_running.side_effect = lambda: next(checks, alive[-1])
    process.children.return_value = []
    return process


class TestOwnedForceStop(unittest.TestCase):
    def _patch_model_import(self):
        fake_models = types.ModuleType('apps.perf_testing.models')
        fake_models.PerfExecution = FakeExecution
        return mock.patch.dict(sys.modules, {'apps.perf_testing.models': fake_models})

    def _patch_queryset(self, execution, events):
        return mock.patch.object(
            FakeExecution.objects, 'filter', side_effect=_manager_filter(execution, events))

    @contextmanager
    def _patch_stop(self, execution, process, events, empty=True, group=None, signal_ok=True):
        with ExitStack() as stack:
            stack.enter_context(self._patch_model_import())
            stack.enter_context(mock.patch.object(executor, '_hostname', return_value='owned-worker'))
            stack.enter_context(mock.patch('psutil.Process', return_value=process))
            stack.enter_context(self._patch_queryset(execution, events))
            stack.enter_context(mock.patch.object(
                executor, '_owned_worker_process_group',
                return_value=group or (process.pid, None), create=True))
            group_empty = stack.enter_context(mock.patch.object(
                executor, '_process_group_is_empty', create=True))
            if isinstance(empty, list):
                group_empty.side_effect = [(is_empty, None) for is_empty in empty]
            else:
                group_empty.return_value = (empty, None)
            signals = []
            signal_group = stack.enter_context(mock.patch.object(
                executor, '_signal_owned_process_group',
                side_effect=lambda pgid, force=False: (
                    signals.append((pgid, force)) or signal_ok), create=True))
            push = stack.enter_context(mock.patch.object(
                executor, 'push_update',
                side_effect=lambda _id, payload: events.append(('push', payload))))
            stack.enter_context(mock.patch.object(executor, '_captured_pidfds_exited', return_value=True, create=True))
            stack.enter_context(mock.patch.object(executor.time, 'sleep', return_value=None))
            yield push, signals, group_empty, signal_group

    def test_force_stop_waits_for_owned_group_empty_before_persist_and_push(self):
        execution = FakeExecution()
        events = []
        process = _worker()
        with self._patch_stop(execution, process, events, empty=True) as (push, signals, _empty, _signal):
            ok, message = executor.stop_execution(execution, graceful=False)

        self.assertTrue(ok, message)
        self.assertEqual(execution.status, 'STOPPED')
        self.assertEqual(signals, [(process.pid, True)])
        process.children.assert_not_called()
        terminal_index = next(i for i, event in enumerate(events)
                              if event[0] == 'update' and event[2].get('status') == 'STOPPED')
        push_index = next(i for i, event in enumerate(events) if event[0] == 'push')
        self.assertEqual(events[terminal_index][1]['process_pid'], execution.process_pid)
        self.assertLess(terminal_index, push_index)
        self.assertEqual(events[push_index][1]['status'], 'STOPPED')
        self.assertIn('强制', message)
        self.assertEqual(events[push_index][1]['message'], message)
        self.assertTrue(events[push_index][1]['finished'])
        push.assert_called_once()

    def test_graceful_stop_without_escalation_reports_normal_stop(self):
        execution = FakeExecution()
        process = _worker()
        with self._patch_stop(execution, process, [], empty=True) as (push, signals, _empty, _signal):
            ok, message = executor.stop_execution(execution, graceful=True)
        self.assertTrue(ok, message)
        self.assertEqual(signals, [(process.pid, False)])
        self.assertIn('优雅', message)
        self.assertEqual(push.call_args.args[1]['message'], message)

    def test_graceful_timeout_escalates_only_the_owned_group(self):
        execution = FakeExecution()
        events = []
        process = _worker()
        with self._patch_stop(
                execution, process, events, empty=[False, True]) as (_push, signals, _empty, _signal), \
                mock.patch.object(executor, 'STOP_GRACE_SECONDS', 0), \
                mock.patch.object(executor, 'STOP_FORCE_WAIT_SECONDS', 0.2):
            ok, message = executor.stop_execution(execution, graceful=True)

        self.assertTrue(ok, message)
        self.assertIn('强制', message)
        self.assertEqual(signals, [(process.pid, False), (process.pid, True)])
        process.children.assert_not_called()

    def test_late_orphaned_child_keeps_group_nonempty_after_worker_exit(self):
        execution = FakeExecution()
        events = []
        process = _worker(alive=(True, False))
        # The initial recursive snapshot would be empty, but a late child has
        # inherited the worker's session and remains in its process group.
        with self._patch_stop(
                execution, process, events, empty=False) as (push, signals, _empty, _signal), \
                mock.patch.object(executor, 'STOP_FORCE_WAIT_SECONDS', 0):
            ok, _message = executor.stop_execution(execution, graceful=False)

        self.assertFalse(ok)
        self.assertEqual(execution.status, 'STOPPING')
        self.assertEqual(signals, [(process.pid, True)])
        process.children.assert_not_called()
        self.assertFalse(any(event[0] == 'update' and event[2].get('status') == 'STOPPED'
                             for event in events))
        push.assert_not_called()

    def test_missing_pid_during_spawn_gap_stays_stopping_for_retry(self):
        execution = FakeExecution()
        execution.process_pid = None
        events = []
        with self._patch_model_import(), \
                mock.patch.object(executor, '_hostname', return_value='owned-worker'), \
                self._patch_queryset(execution, events), \
                mock.patch.object(executor, 'push_update') as push:
            ok, _message = executor.stop_execution(execution, graceful=False)

        self.assertFalse(ok)
        self.assertEqual(execution.status, 'STOPPING')
        self.assertFalse(any(event[0] == 'update' and event[2].get('status') == 'STOPPED'
                             for event in events))
        push.assert_not_called()

    def test_invalid_session_boundary_sends_no_signal_and_does_not_finalize(self):
        execution = FakeExecution()
        events = []
        process = _worker()
        with self._patch_stop(
                execution, process, events, empty=True,
                group=(None, 'worker is not its own session leader')) as (push, signals, _empty, _signal):
            ok, _message = executor.stop_execution(execution, graceful=False)

        self.assertFalse(ok)
        self.assertEqual(execution.status, 'STOPPING')
        self.assertEqual(signals, [])
        self.assertFalse(any(event[0] == 'update' and event[2].get('status') == 'STOPPED'
                             for event in events))
        push.assert_not_called()

    def test_group_signal_failure_does_not_finalize(self):
        execution = FakeExecution()
        events = []
        process = _worker()
        with self._patch_stop(
                execution, process, events, empty=True, signal_ok=False) as (push, signals, _empty, _signal):
            ok, _message = executor.stop_execution(execution, graceful=False)

        self.assertFalse(ok)
        self.assertEqual(execution.status, 'STOPPING')
        self.assertEqual(signals, [(process.pid, True)])
        self.assertFalse(any(event[0] == 'update' and event[2].get('status') == 'STOPPED'
                             for event in events))
        push.assert_not_called()

    def test_platform_without_posix_group_support_fails_closed(self):
        process = _worker()
        with mock.patch.object(executor.os, 'name', 'nt'):
            group, error = executor._owned_worker_process_group(process)

        self.assertIsNone(group)
        self.assertIn('无法安全管理', error)

    @contextmanager
    def _pidfds(self, process):
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(executor.os, 'name', 'posix'))
            getpgid = stack.enter_context(mock.patch.object(executor.os, 'getpgid', return_value=process.pid, create=True))
            stack.enter_context(mock.patch.object(executor.os, 'getsid', return_value=process.pid, create=True))
            killpg = stack.enter_context(mock.patch.object(executor.os, 'killpg', create=True))
            stack.enter_context(mock.patch.object(executor.os, 'pidfd_open', return_value=910, create=True))
            signal_fd = stack.enter_context(mock.patch.object(executor.signal, 'pidfd_send_signal', create=True))
            closed = stack.enter_context(mock.patch.object(executor.os, 'close'))
            stack.enter_context(mock.patch.object(executor.signal, 'SIGKILL', 9, create=True))
            yield getpgid, killpg, signal_fd, closed

    def test_posix_pidfds_signal_only_captured_processes(self):
        process = _worker(alive=(True,))
        with self._pidfds(process) as (getpgid, killpg, signal_fd, closed):
            group, error = executor._owned_worker_process_group(process)
            self.assertIsNone(error)
            self.assertEqual(group, process.pid)
            self.assertTrue(executor._signal_owned_process_group(group, force=False))
            self.assertTrue(executor._signal_owned_process_group(group, force=True))
            self.assertEqual(signal_fd.call_args_list, [
                mock.call(910, executor.signal.SIGTERM),
                mock.call(910, executor.signal.SIGKILL),
            ])
            killpg.assert_not_called()
            killpg.side_effect = ProcessLookupError
            self.assertEqual(executor._process_group_is_empty(group), (True, None))
            killpg.assert_called_once_with(process.pid, 0)
            getpgid.return_value = process.pid + 1
            invalid, error = executor._owned_worker_process_group(process)
            self.assertIsNone(invalid)
            self.assertIsNotNone(error)
            getattr(group, 'close', lambda: None)()
            closed.assert_called_once_with(910)

    def test_exited_worker_identity_cannot_bind_a_numeric_group(self):
        process = _worker(alive=(False,))
        with self._pidfds(process) as (_getpgid, killpg, signal_fd, _closed):
            group, error = executor._owned_worker_process_group(process)
        self.assertIsNone(group)
        self.assertIsNotNone(error)
        killpg.assert_not_called()
        signal_fd.assert_not_called()

    def test_captured_descendants_escalate_after_worker_identity_exits(self):
        process = _worker(alive=(True,))
        child = _worker(alive=(True,))
        child.pid = process.pid + 1
        process.children.return_value = [child]
        with self._pidfds(process) as (_getpgid, killpg, signal_fd, _closed), \
                mock.patch.object(executor.os, 'pidfd_open', side_effect=[910, 911]):
            group, error = executor._owned_worker_process_group(process)
            self.assertIsNone(error)
            self.assertTrue(executor._signal_owned_process_group(group, force=False))
            process.is_running.side_effect = None
            process.is_running.return_value = False
            self.assertTrue(executor._signal_owned_process_group(group, force=True))
            self.assertIn(mock.call(911, executor.signal.SIGKILL), signal_fd.call_args_list)
            group.close()
        killpg.assert_not_called()

    def test_wait_requires_both_group_and_captured_handles_to_exit(self):
        import select
        process = _worker(alive=(True,))
        poller = mock.Mock()
        poller.poll.return_value = []
        with self._pidfds(process), \
                mock.patch.object(select, 'poll', return_value=poller, create=True), \
                mock.patch.object(executor, '_process_group_is_empty', return_value=(True, None)):
            group, error = executor._owned_worker_process_group(process)
            self.assertIsNone(error)
            self.assertEqual(executor._wait_for_process_group_exit(group, 0), (False, None))
            poller.poll.return_value = [(910, 1)]
            self.assertEqual(executor._wait_for_process_group_exit(group, 0), (True, None))
            group.close()

    def test_captured_pidfd_remains_bound_after_session_membership_changes(self):
        process = _worker(alive=(True,))
        with self._pidfds(process) as (getpgid, killpg, signal_fd, _closed):
            group, error = executor._owned_worker_process_group(process)
            self.assertIsNone(error)
            getpgid.return_value = process.pid + 1
            self.assertTrue(executor._signal_owned_process_group(group, force=False))
            group.close()
        signal_fd.assert_called_once_with(910, executor.signal.SIGTERM)
        killpg.assert_not_called()

    def test_pidfd_capture_signals_descendants_before_the_worker(self):
        process = _worker(alive=(True,))
        child = _worker(alive=(True,))
        child.pid = process.pid + 1
        process.children.return_value = [child]
        with self._pidfds(process) as (_getpgid, killpg, signal_fd, closed), \
                mock.patch.object(executor.os, 'pidfd_open', side_effect=[910, 911]):
            group, error = executor._owned_worker_process_group(process)
            self.assertIsNone(error)
            self.assertTrue(executor._signal_owned_process_group(group, force=True))
            self.assertEqual(signal_fd.call_args_list, [
                mock.call(911, executor.signal.SIGKILL),
                mock.call(910, executor.signal.SIGKILL),
            ])
            group.close()
            self.assertEqual({c.args[0] for c in closed.call_args_list}, {910, 911})
        killpg.assert_not_called()

    def test_rejected_child_pidfd_closes_all_handles_without_signals(self):
        process = _worker(alive=(True,))
        child = _worker(alive=(False,))
        child.pid = process.pid + 1
        process.children.return_value = [child]
        with self._pidfds(process) as (_getpgid, killpg, signal_fd, closed), \
                mock.patch.object(executor.os, 'pidfd_open', side_effect=[910, 911]):
            group, error = executor._owned_worker_process_group(process)
            self.assertIsNone(group)
            self.assertIsNotNone(error)
            self.assertEqual({c.args[0] for c in closed.call_args_list}, {910, 911})
        signal_fd.assert_not_called()
        killpg.assert_not_called()

    def test_pidfd_signal_does_not_resolve_a_reused_numeric_group(self):
        process = _worker(alive=(True,))
        numeric_targets = []
        with self._pidfds(process) as (_getpgid, killpg, signal_fd, _closed):
            group, error = executor._owned_worker_process_group(process)
            self.assertIsNone(error)
            # A nonzero numeric signal would now target a replacement group.
            killpg.side_effect = lambda _pid, sig: numeric_targets.append(sig) if sig else None
            self.assertTrue(executor._signal_owned_process_group(group, force=True))
            self.assertEqual(numeric_targets, [])
            signal_fd.assert_called_once_with(910, executor.signal.SIGKILL)
            getattr(group, 'close', lambda: None)()

    def test_force_stop_refuses_a_remote_host_when_pid_is_missing(self):
        execution = FakeExecution()
        execution.process_pid = None
        execution.worker_host = 'remote-worker'
        events = []
        with (
                self._patch_model_import(),
                mock.patch.object(executor, '_hostname', return_value='owned-worker'),
                self._patch_queryset(execution, events),
                mock.patch.object(executor, 'push_update') as push,
        ):
            ok, _message = executor.stop_execution(execution, graceful=False)

        self.assertFalse(ok)
        self.assertEqual(execution.status, 'RUNNING')
        self.assertEqual(events, [])
        push.assert_not_called()

    def test_force_stop_refuses_a_pid_whose_command_does_not_match_execution(self):
        execution = FakeExecution()
        events = []
        process = _worker(execution_id=999)
        with self._patch_model_import(), \
                mock.patch.object(executor, '_hostname', return_value='owned-worker'), \
                mock.patch('psutil.Process', return_value=process), \
                self._patch_queryset(execution, events), \
                mock.patch.object(executor, 'push_update') as push:
            ok, _message = executor.stop_execution(execution, graceful=False)

        self.assertFalse(ok)
        self.assertEqual(execution.status, 'RUNNING')
        process.children.assert_not_called()
        push.assert_not_called()
        self.assertEqual(events, [])


if __name__ == '__main__':
    unittest.main()
