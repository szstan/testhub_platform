import pytest
from django.contrib.auth import get_user_model
from unittest.mock import patch

from apps.ui_automation.case_runner import execute_case_execution
from apps.ui_automation.models import TestCase as UiTestCase, UiProject
from apps.ui_automation.workbench import create_case_execution

User = get_user_model()


@pytest.mark.django_db
@pytest.mark.parametrize('revocation', ['membership', 'inactive_actor'])
def test_case_worker_rechecks_actor_and_project_before_starting_run(revocation):
    owner = User.objects.create_user(username=f'review-case-owner-{revocation}', password='pass')
    actor = User.objects.create_user(username=f'review-case-actor-{revocation}', password='pass')
    project = UiProject.objects.create(
        name=f'review-case-project-{revocation}',
        base_url='https://case.example.test',
        owner=owner,
    )
    project.members.add(actor)
    case = UiTestCase.objects.create(
        project=project,
        name=f'review-case-{revocation}',
        created_by=actor,
    )
    execution, replayed, conflict, _execution_id = create_case_execution(
        case,
        actor,
        {'engine': 'playwright', 'browser': 'chrome', 'headless': True},
    )
    assert not replayed and not conflict

    if revocation == 'membership':
        project.members.remove(actor)
    else:
        actor.is_active = False
        actor.save(update_fields=['is_active'])

    with patch('apps.ui_automation.views.TestCaseViewSet.run') as run_case:
        result = execute_case_execution(execution.pk, str(execution.dispatch_claim))

    execution.refresh_from_db()
    assert result is False
    assert execution.status == 'error'
    assert execution.failure_stage == 'authorization'
    assert execution.error_message
    assert execution.finished_at is not None
    assert execution.worker_lease_expires_at is None
    run_case.assert_not_called()


@pytest.mark.django_db
def test_case_worker_rejects_case_reassigned_to_an_unavailable_project():
    actor = User.objects.create_user(username='review-case-reassigned-actor', password='pass')
    other_owner = User.objects.create_user(username='review-case-reassigned-owner', password='pass')
    project = UiProject.objects.create(
        name='review-case-project-original',
        base_url='https://original.example.test',
        owner=actor,
    )
    foreign_project = UiProject.objects.create(
        name='review-case-project-foreign',
        base_url='https://foreign.example.test',
        owner=other_owner,
    )
    case = UiTestCase.objects.create(project=project, name='review-case-reassigned', created_by=actor)
    execution, _replayed, _conflict, _execution_id = create_case_execution(
        case,
        actor,
        {'engine': 'playwright', 'browser': 'chrome', 'headless': True},
    )
    UiTestCase.objects.filter(pk=case.pk).update(project=foreign_project)

    with patch('apps.ui_automation.views.TestCaseViewSet.run') as run_case:
        result = execute_case_execution(execution.pk, str(execution.dispatch_claim))

    execution.refresh_from_db()
    assert result is False
    assert execution.status == 'error'
    assert execution.failure_stage == 'authorization'
    run_case.assert_not_called()
