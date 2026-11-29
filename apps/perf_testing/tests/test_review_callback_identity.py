from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from apps.executions.source_workers import _performance_execute
from apps.perf_testing.models import PerfProject, PerfScenario
from apps.perf_testing.services import executor
from apps.users.models import User


@pytest.mark.django_db
def test_public_script_resolver_drops_untrusted_callback_metadata():
    user = User.objects.create_user(username='review-perf-client', password='pass')
    project = PerfProject.objects.create(name='review public resolver', owner=user)
    scenario = PerfScenario.objects.create(project=project, name='public resolver', created_by=user)
    passing = {'passed': True, 'errors': [], 'warnings': [], 'estimated': {}}
    client_metadata = {
        'job_id': 9001,
        'attempt_id': 9002,
        'worker_claim_id': 'attacker-controlled',
        'extra': 'must not survive',
    }

    with patch('apps.perf_testing.services.executor.preflight', return_value=passing), patch(
        'apps.perf_testing.services.executor.spawn_execution', side_effect=lambda execution: execution,
    ):
        execution, _check = executor.start_execution(
            scenario,
            user=user,
            script_ref={'mode': 'scenario', 'unified_execution': client_metadata},
        )

    assert execution is not None
    assert 'unified_execution' not in execution.script_ref


@pytest.mark.django_db
def test_internal_worker_passes_callback_outside_the_public_script_reference():
    user = User.objects.create_user(username='review-perf-worker', password='pass')
    project = PerfProject.objects.create(name='review worker binding', owner=user)
    scenario = SimpleNamespace(project=project)
    job = SimpleNamespace(
        pk=41,
        final_attempt_id=7,
        refresh_from_db=Mock(),
    )
    attempt = SimpleNamespace(pk=42)
    binding = SimpleNamespace(metadata={'approved': True}, source_project_id=str(project.pk))
    reference = SimpleNamespace(kind='scenario')
    claim_id = 'trusted-worker-claim'
    expected = {'job_id': job.pk, 'attempt_id': attempt.pk, 'worker_claim_id': claim_id}

    with patch('apps.executions.source_workers.resolve_native_source', return_value=scenario), patch(
        'apps.perf_testing.services.executor.start_execution',
        return_value=(SimpleNamespace(pk=70), {'passed': True}),
    ) as start_execution:
        result = _performance_execute(job, attempt, reference, binding, user, claim_id, Mock())

    assert result['performance_execution_id'] == 70
    assert start_execution.call_args.kwargs['unified_execution'] == expected
    assert 'script_ref' not in start_execution.call_args.kwargs


@pytest.mark.django_db
def test_trusted_callback_is_attached_only_after_script_resolution():
    user = User.objects.create_user(username='review-perf-trusted', password='pass')
    project = PerfProject.objects.create(name='review trusted callback', owner=user)
    scenario = PerfScenario.objects.create(project=project, name='trusted callback', created_by=user)
    passing = {'passed': True, 'errors': [], 'warnings': [], 'estimated': {}}
    trusted_callback = {'job_id': 31, 'attempt_id': 32, 'worker_claim_id': 'worker-claim'}

    with patch('apps.perf_testing.services.executor.preflight', return_value=passing), patch(
        'apps.perf_testing.services.executor.spawn_execution', side_effect=lambda execution: execution,
    ):
        execution, _check = executor.start_execution(
            scenario,
            user=user,
            script_ref={'mode': 'scenario', 'unified_execution': {'job_id': 999}},
            unified_execution=trusted_callback,
        )

    assert execution.script_ref['unified_execution'] == {**trusted_callback, 'callback_state': 'pending'}
