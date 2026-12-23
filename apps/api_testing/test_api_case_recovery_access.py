"""History GETs do not synchronously recover stale API case executions."""
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.api_testing.models import ApiCaseExecution, ApiProject, ApiTestCase
from apps.api_testing.test_execution_integration import graph


@pytest.mark.parametrize('detail', [False, True])
def test_history_get_does_not_recover_stale_visible_or_foreign_executions(graph, detail):
    old = timezone.now() - timedelta(hours=1)
    case = ApiTestCase.objects.create(project=graph.project, name='Visible case', created_by=graph.owner)
    ApiCaseExecution.objects.bulk_create([
        ApiCaseExecution(
            project=graph.project, test_case=case, test_case_name=f'{case.name}-{index}', executed_by=graph.owner,
            status='RUNNING', start_time=old, heartbeat_at=old,
        )
        for index in range(120)
    ])
    stale = ApiCaseExecution.objects.get(
        project=graph.project, test_case=case, test_case_name=f'{case.name}-0',
    )
    outsider = get_user_model().objects.create_user(username='other-recovery-owner')
    foreign_project = ApiProject.objects.create(
        name='Private project', project_type='HTTP', status='IN_PROGRESS', owner=outsider,
    )
    foreign = ApiCaseExecution.objects.create(
        project=foreign_project, test_case_name='Private execution', executed_by=outsider,
        status='RUNNING', start_time=old, heartbeat_at=old,
    )
    url = f'/api/api-testing/case-executions/{stale.pk}/' if detail else f'/api/api-testing/test-cases/{case.pk}/executions/'
    with patch('apps.api_testing.case_tasks.reconcile_stale_api_case_executions') as reconcile, patch(
        'apps.api_testing.utils.guarded_request',
    ) as transport:
        response = graph.client.get(url)
    assert response.status_code == 200, response.data
    record = response.data if detail else response.data['results'][0]
    assert record['status'] == 'RUNNING'
    assert record['error_message'] == ''
    stale.refresh_from_db()
    foreign.refresh_from_db()
    assert stale.status == 'RUNNING'
    assert stale.end_time is None
    assert foreign.status == 'RUNNING'
    assert foreign.end_time is None
    reconcile.assert_not_called()
    transport.assert_not_called()
