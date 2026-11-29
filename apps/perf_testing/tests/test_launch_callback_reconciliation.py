from unittest.mock import patch

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.executions.adapters import PerformanceExecutorAdapter
from apps.executions.models import ExecutionJob
from apps.executions.worker_leases import claim_attempt
from apps.perf_testing.models import PerfExecution, PerfProject, PerfScenario
from apps.perf_testing.services import executor
from apps.perf_testing.views import PerfScenarioViewSet
from apps.projects.models import Project
from apps.users.models import User


@pytest.fixture
def performance_callbacks(db):
    user = User.objects.create_user(username='launch-perf-owner', password='pass')
    native = PerfProject.objects.create(name='launch native', owner=user)
    project = Project.objects.create(name='launch unified', owner=user)
    scenario = PerfScenario.objects.create(project=native, name='callback scenario', created_by=user)

    def create(*, unified=True, legacy=False):
        reference = {}
        job = None
        if unified:
            job = ExecutionJob.objects.create(
                project=project, requested_by=user, source_type='performance',
                source_id=f'performance:scenario:{scenario.pk}',
            )
            receipt = PerformanceExecutorAdapter(dispatcher=lambda *_: 'test-launch').submit(job)
            claim = claim_attempt(job.pk, receipt.attempt_id, 'test-launch')
            reference = {'unified_execution': {
                'job_id': job.pk, 'attempt_id': receipt.attempt_id, 'worker_claim_id': claim,
            }}
            if not legacy:
                reference['unified_execution']['callback_state'] = 'pending'
        execution = PerfExecution.objects.create(
            project=native, scenario=scenario, execution_no=PerfExecution.generate_execution_no(),
            status='COMPLETED', sla_result='PASSED', script_ref=reference,
        )
        return execution, job

    return create, user, scenario


def test_pending_legacy_callback_survives_more_than_100_newer_manual_runs(performance_callbacks):
    create, _user, _scenario = performance_callbacks
    execution, job = create(legacy=True)
    for _ in range(105):
        create(unified=False)
    assert executor.reconcile_unified_completions(limit=100) == 1
    job.refresh_from_db()
    execution.refresh_from_db()
    assert job.final_status == 'passed'
    assert job.final_result['performance_execution_id'] == execution.pk
    assert execution.script_ref['unified_execution']['callback_state'] == 'delivered'
    with patch('apps.executions.result_events.ResultEventIngestor.ingest') as ingest:
        assert executor.reconcile_unified_completions(limit=100) == 0
    ingest.assert_not_called()


def test_failed_callback_rotates_behind_another_pending_callback(performance_callbacks):
    create, _user, _scenario = performance_callbacks
    failed, failed_job = create()
    delivered, delivered_job = create()
    with patch('apps.executions.result_events.ResultEventIngestor.ingest', side_effect=RuntimeError('temporary outage')):
        assert executor.reconcile_unified_completions(limit=1) == 0
    failed.refresh_from_db()
    assert failed.script_ref['unified_execution']['callback_state'] == 'pending'
    assert failed.script_ref['unified_execution']['callback_attempted_at']
    assert executor.reconcile_unified_completions(limit=1) == 1
    delivered_job.refresh_from_db()
    failed_job.refresh_from_db()
    assert delivered_job.final_status == 'passed'
    assert failed_job.final_status != 'passed'
    assert executor.reconcile_unified_completions(limit=1) == 1
    failed_job.refresh_from_db()
    assert failed_job.final_status == 'passed'


def test_orphaned_callback_is_explicit_and_not_retried(performance_callbacks):
    create, _user, _scenario = performance_callbacks
    execution, job = create()
    job.delete()
    assert executor.reconcile_unified_completions() == 0
    execution.refresh_from_db()
    assert execution.script_ref['unified_execution']['callback_state'] == 'orphaned'
    with patch('apps.executions.result_events.ResultEventIngestor.ingest') as ingest:
        assert executor.reconcile_unified_completions() == 0
    ingest.assert_not_called()


def test_preflight_action_does_not_create_or_start_any_execution(performance_callbacks):
    _create, user, scenario = performance_callbacks
    request = APIRequestFactory().post('/preflight/', {}, format='json')
    force_authenticate(request, user)
    with patch.object(executor, 'preflight', return_value={'passed': True, 'estimated': {'peak_concurrency': 1}}), patch.object(executor, 'start_execution') as start:
        response = PerfScenarioViewSet.as_view({'post': 'preflight'})(request, pk=scenario.pk)
    assert response.status_code == 200
    assert response.data['passed'] is True
    assert PerfExecution.objects.count() == 0
    start.assert_not_called()


def test_uploaded_script_debug_cannot_silently_debug_generated_steps(performance_callbacks):
    _create, user, scenario = performance_callbacks
    request = APIRequestFactory().post('/debug/', {'script_ref': {'mode': 'script', 'data_file_id': 17}}, format='json')
    force_authenticate(request, user)
    with patch('apps.perf_testing.views.resolve_script_ref', return_value=({'mode': 'script', 'data_file_id': 17}, None)), patch.object(executor, 'debug_run') as debug:
        response = PerfScenarioViewSet.as_view({'post': 'debug'})(request, pk=scenario.pk)
    assert response.status_code == 400
    assert 'JMX' in response.data['error']
    debug.assert_not_called()
