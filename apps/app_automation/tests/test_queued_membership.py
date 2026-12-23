from unittest.mock import patch

import pytest

from apps.app_automation import tasks
from apps.app_automation.models import AppTestExecution
from apps.app_automation.tests.test_execution_admission import execution_fixture, case_url, suite_url, BATCH_URL


def enqueue_as_member(f, kind):
    f.project.members.add(f.other)
    f.client.force_authenticate(f.other)
    body = {'device_id': f.device.device_id, 'auto_lock': True, 'expected_user_id': f.other.pk}
    if kind == 'suite':
        worker, url = tasks.execute_app_suite_task, suite_url(f.suite)
    elif kind == 'batch':
        worker, url = tasks.execute_app_batch_task, BATCH_URL
        body['case_ids'] = [f.first.pk, f.second.pk]
    else:
        worker, url = tasks.execute_app_test_task, case_url(f.first)
    with patch.object(worker, 'apply_async') as publish:
        response = f.client.post(url, body, format='json')
    assert response.status_code == 200, response.data
    dispatch = publish.call_args.kwargs
    return lambda: worker.run(*dispatch['args'], **dispatch['kwargs'])


@pytest.fixture
def runner():
    with (patch('apps.app_automation.device_pool.Thread'), patch.object(tasks, 'send_execution_update'),
          patch('apps.app_automation.executors.test_executor.AppTestExecutor') as executor):
        yield executor.return_value.run_tests


@pytest.mark.parametrize('kind', ['case', 'suite', 'batch'])
@pytest.mark.parametrize('existing_lease', [True, False])
def test_revoked_after_enqueue_never_starts_legacy_execution(execution_fixture, runner, kind, existing_lease):
    f = execution_fixture
    if existing_lease:
        f.device.lock(f.other)
    run = enqueue_as_member(f, kind)
    f.project.members.remove(f.other)
    run()
    runner.assert_not_called()
    executions = list(AppTestExecution.objects.filter(device=f.device))
    assert len(executions) == (1 if kind == 'case' else 2)
    for record in executions:
        assert record.status == 'error' and record.started_at is None and record.finished_at
        assert '权限已失效' in record.error_message and not record.device_action_pending
    f.device.refresh_from_db()
    assert f.device.locked_by_id == (f.other.pk if existing_lease else None)
    if kind == 'suite':
        f.suite.refresh_from_db()
        assert f.suite.execution_status == 'error' and f.suite.failed_count == 2


def test_missing_case_cannot_mark_io_pending(execution_fixture, runner):
    f = execution_fixture
    run = enqueue_as_member(f, 'case')
    AppTestExecution.objects.filter(device=f.device).update(test_case=None)
    run()
    runner.assert_not_called()
    record = AppTestExecution.objects.get(device=f.device)
    assert record.status == 'error' and not record.device_action_pending
    assert '权限已失效' in record.error_message


def test_inaccessible_suite_is_denied_even_if_cases_are_still_visible(execution_fixture, runner):
    from apps.app_automation.models import AppProject

    f = execution_fixture
    run = enqueue_as_member(f, 'suite')
    f.suite.project = AppProject.objects.create(name='Private suite', owner=f.owner)
    f.suite.save(update_fields=['project'])
    run()
    runner.assert_not_called()
    assert AppTestExecution.objects.filter(status='error', started_at=None).count() == 2


def test_revocation_between_claim_and_io_fails_closed(execution_fixture, runner):
    f = execution_fixture
    run = enqueue_as_member(f, 'case')
    admitted = []

    def revoke(**kwargs):
        f.project.members.remove(f.other)
        kwargs['before_device_io']()
        admitted.append(True)

    runner.side_effect = revoke
    run()
    runner.assert_called_once()
    assert not admitted
    record = AppTestExecution.objects.get(device=f.device)
    assert record.status == 'error' and '权限已失效' in record.error_message
    assert not record.device_action_pending
    f.device.refresh_from_db()
    assert f.device.locked_by_id is None


def test_revocation_in_suite_blocks_remaining_cases(execution_fixture, runner):
    f = execution_fixture
    run = enqueue_as_member(f, 'suite')

    def first(**kwargs):
        f.project.members.remove(f.other)
        return {'test_results': {'total': 1, 'passed': 1, 'failed': 0}}

    runner.side_effect = first
    run()
    runner.assert_called_once()
    assert list(AppTestExecution.objects.order_by('pk').values_list('status', flat=True)) == ['completed', 'error']
    f.device.refresh_from_db()
    assert f.device.locked_by_id is None
