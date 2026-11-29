import uuid

import pytest
from django.contrib.auth import get_user_model
from unittest.mock import patch

from apps.ui_automation.models import (
    TestExecution as UiTestExecution,
    TestSuite as UiTestSuite,
    UiProject,
)
from apps.ui_automation.suite_runner import execute_suite_execution

User = get_user_model()


def make_suite_snapshot(suite, *, suite_project_id=None, case_project_id=None):
    return {
        'version': 1,
        'config': {'engine': 'playwright', 'browser': 'chrome', 'headless': True},
        'suite': {
            'id': suite.pk,
            'name': suite.name,
            'project_id': suite.project_id if suite_project_id is None else suite_project_id,
        },
        'base_url': suite.project.base_url,
        'cases': [{
            'id': 1,
            'name': 'frozen case',
            'project_id': suite.project_id if case_project_id is None else case_project_id,
            'steps': [],
        }],
    }


@pytest.mark.django_db
def test_suite_worker_rechecks_current_project_after_environment_preflight():
    actor = User.objects.create_user(username='review-suite-project-actor', password='pass')
    other_owner = User.objects.create_user(username='review-suite-project-other', password='pass')
    project = UiProject.objects.create(
        name='review-suite-project-original',
        base_url='https://original.example.test',
        owner=actor,
    )
    foreign_project = UiProject.objects.create(
        name='review-suite-project-reassigned',
        base_url='https://foreign.example.test',
        owner=other_owner,
    )
    suite = UiTestSuite.objects.create(project=project, name='review-suite-reassigned')
    claim = uuid.uuid4()
    execution = UiTestExecution.objects.create(
        project=project,
        test_suite=suite,
        executed_by=actor,
        status='PENDING',
        dispatch_claim=claim,
        request_snapshot={
            'config': {'engine': 'playwright', 'browser': 'chrome', 'headless': True},
            'cases': [],
        },
    )

    def reassign_project(*_args):
        UiTestSuite.objects.filter(pk=suite.pk).update(project=foreign_project)
        return True, ''

    with patch(
        'apps.ui_automation.suite_runner._check_environment', side_effect=reassign_project,
    ), patch('apps.ui_automation.test_executor.TestExecutor') as runner:
        result = execute_suite_execution(execution.pk, claim)

    execution.refresh_from_db()
    assert result is False
    assert execution.status == 'FAILED'
    assert execution.failure_stage == 'authorization'
    runner.assert_not_called()


@pytest.mark.django_db
@pytest.mark.parametrize('revocation', ['membership', 'inactive_actor'])
def test_suite_worker_rechecks_current_actor_and_project_before_environment_start(revocation):
    owner = User.objects.create_user(username=f'review-suite-owner-{revocation}', password='pass')
    actor = User.objects.create_user(username=f'review-suite-actor-{revocation}', password='pass')
    project = UiProject.objects.create(
        name=f'review-suite-project-{revocation}',
        base_url='https://suite.example.test',
        owner=owner,
    )
    project.members.add(actor)
    suite = UiTestSuite.objects.create(project=project, name=f'review-suite-{revocation}')
    claim = uuid.uuid4()
    execution = UiTestExecution.objects.create(
        project=project,
        test_suite=suite,
        executed_by=actor,
        status='PENDING',
        dispatch_claim=claim,
        request_snapshot={
            'config': {'engine': 'playwright', 'browser': 'chrome', 'headless': True},
            'cases': [],
        },
    )
    if revocation == 'membership':
        project.members.remove(actor)
    else:
        actor.is_active = False
        actor.save(update_fields=['is_active'])

    with patch('apps.ui_automation.suite_runner._check_environment') as check_environment:
        result = execute_suite_execution(execution.pk, claim)

    execution.refresh_from_db()
    suite.refresh_from_db()
    assert result is False
    assert execution.status == 'FAILED'
    assert execution.failure_stage == 'authorization'
    assert execution.finished_at is not None
    assert execution.worker_lease_expires_at is None
    assert suite.execution_status == 'failed'
    check_environment.assert_not_called()


@pytest.mark.django_db
def test_suite_worker_rejects_a_project_a_snapshot_after_suite_moves_to_accessible_project_b():
    owner_a = User.objects.create_user(username='review-suite-move-owner-a', password='pass')
    owner_b = User.objects.create_user(username='review-suite-move-owner-b', password='pass')
    actor = User.objects.create_user(username='review-suite-move-actor', password='pass')
    project_a = UiProject.objects.create(
        name='review-suite-move-project-a', base_url='https://a.example.test', owner=owner_a,
    )
    project_b = UiProject.objects.create(
        name='review-suite-move-project-b', base_url='https://b.example.test', owner=owner_b,
    )
    project_a.members.add(actor)
    project_b.members.add(actor)
    suite = UiTestSuite.objects.create(project=project_a, name='review-suite-move')
    claim = uuid.uuid4()
    execution = UiTestExecution.objects.create(
        project=project_a,
        test_suite=suite,
        executed_by=actor,
        status='PENDING',
        dispatch_claim=claim,
        request_snapshot=make_suite_snapshot(suite),
    )

    def revoke_a_and_move_suite(*_args):
        project_a.members.remove(actor)
        UiTestSuite.objects.filter(pk=suite.pk).update(project=project_b)
        return True, ''

    with patch(
        'apps.ui_automation.suite_runner._check_environment',
        side_effect=revoke_a_and_move_suite,
    ) as check_environment, patch('apps.ui_automation.test_executor.TestExecutor') as runner:
        result = execute_suite_execution(execution.pk, claim)

    execution.refresh_from_db()
    assert result is False
    assert execution.status == 'FAILED'
    assert execution.failure_stage == 'authorization'
    assert '冻结快照' in execution.error_message
    check_environment.assert_called_once()
    runner.assert_not_called()


@pytest.mark.django_db
@pytest.mark.parametrize('mismatched_source', ['suite_snapshot', 'case_snapshot'])
def test_suite_worker_rejects_foreign_project_sources_in_frozen_snapshot(mismatched_source):
    actor = User.objects.create_user(
        username=f'review-suite-snapshot-source-{mismatched_source}', password='pass',
    )
    project = UiProject.objects.create(
        name=f'review-suite-source-project-{mismatched_source}',
        base_url='https://source.example.test',
        owner=actor,
    )
    foreign_project = UiProject.objects.create(
        name=f'review-suite-foreign-project-{mismatched_source}',
        base_url='https://foreign.example.test',
        owner=User.objects.create_user(
            username=f'review-suite-source-other-{mismatched_source}', password='pass',
        ),
    )
    suite = UiTestSuite.objects.create(
        project=project, name=f'review-suite-source-{mismatched_source}',
    )
    snapshot = make_suite_snapshot(suite)
    if mismatched_source == 'suite_snapshot':
        snapshot['suite']['project_id'] = foreign_project.pk
    else:
        snapshot['cases'][0]['project_id'] = foreign_project.pk
    claim = uuid.uuid4()
    execution = UiTestExecution.objects.create(
        project=project,
        test_suite=suite,
        executed_by=actor,
        status='PENDING',
        dispatch_claim=claim,
        request_snapshot=snapshot,
    )

    with patch('apps.ui_automation.suite_runner._check_environment') as check_environment, patch(
        'apps.ui_automation.test_executor.TestExecutor',
    ) as runner:
        result = execute_suite_execution(execution.pk, claim)

    execution.refresh_from_db()
    assert result is False
    assert execution.status == 'FAILED'
    assert execution.failure_stage == 'authorization'
    check_environment.assert_not_called()
    runner.assert_not_called()


@pytest.mark.django_db
def test_suite_worker_keeps_legacy_snapshot_without_project_metadata_compatible():
    actor = User.objects.create_user(username='review-suite-legacy-snapshot-actor', password='pass')
    project = UiProject.objects.create(
        name='review-suite-legacy-snapshot-project',
        base_url='https://legacy.example.test',
        owner=actor,
    )
    suite = UiTestSuite.objects.create(project=project, name='review-suite-legacy-snapshot')
    claim = uuid.uuid4()
    execution = UiTestExecution.objects.create(
        project=project,
        test_suite=suite,
        executed_by=actor,
        status='PENDING',
        dispatch_claim=claim,
        request_snapshot={
            'config': {'engine': 'playwright', 'browser': 'chrome', 'headless': True},
            'cases': [{'id': 1, 'name': 'legacy case', 'steps': []}],
        },
    )

    with patch('apps.ui_automation.suite_runner._check_environment', return_value=(True, '')), patch(
        'apps.ui_automation.test_executor.TestExecutor',
    ) as runner:
        result = execute_suite_execution(execution.pk, claim)

    assert result is True
    runner.return_value.run.assert_called_once()
