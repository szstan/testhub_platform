from unittest.mock import patch

import pytest
from rest_framework.test import APIClient

from apps.executions.adapters import ApiExecutorAdapter
from apps.executions.tests.test_adapters import adapter_job


@pytest.mark.parametrize('body,expected', [
    ({}, 202), ({'automatic': False}, 202), ({'automatic': 'false'}, 202),
    ({'automatic': '0'}, 202), ({'automatic': True}, 409), ({'automatic': 'true'}, 409),
    ({'automatic': 'sometimes'}, 400), ({'automatic': None}, 400), ({'automatic': []}, 400),
])
def test_retry_boolean_matches_manual_and_automatic_policies(adapter_job, body, expected):
    job = adapter_job
    client = APIClient()
    client.force_authenticate(job.requested_by)
    adapter = ApiExecutorAdapter(dispatcher=lambda _job, attempt: str(attempt.pk))
    first = adapter.submit(job)
    adapter.collect_result(job, job.attempts.get(pk=first.attempt_id), {'status': 'failed', 'error_type': 'timeout'})
    with patch('apps.executions.views.get_executor_adapter', return_value=adapter):
        response = client.post(f'/api/executions/jobs/{job.pk}/retry/', body, format='json')
    assert response.status_code == expected, response.data
    assert job.attempts.count() == (2 if expected == 202 else 1)
    if expected == 409:
        assert 'NO_AUTOMATIC_POLICY' in response.data['detail']
    elif expected == 400:
        assert 'automatic' in response.data
    else:
        assert job.attempts.get(pk=first.attempt_id).retry_mode == 'manual'
