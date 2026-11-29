"""Regression coverage for queued API case actors revoked before HTTP transport."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.api_testing.case_tasks import execute_api_case_execution
from apps.api_testing.models import ApiCaseExecution, ApiCollection, ApiProject, ApiRequest
from apps.api_testing.test_api_cases import _response
from apps.api_testing.test_review_api_lifecycle import _create_case, _execution


@pytest.fixture
def api_graph(db):
    user = get_user_model().objects.create_user(username='r2-inactive-api-actor')
    project = ApiProject.objects.create(
        name='Inactive actor project', project_type='HTTP', status='IN_PROGRESS', owner=user,
    )
    collection = ApiCollection.objects.create(name='Inactive actor collection', project=project)
    request = ApiRequest.objects.create(
        collection=collection,
        name='Inactive actor request',
        method='GET',
        url='https://api.example.test/resource',
        created_by=user,
    )
    client = APIClient()
    client.force_authenticate(user=user)
    return SimpleNamespace(user=user, project=project, request=request, client=client)


@pytest.mark.django_db
def test_queued_case_worker_rejects_actor_deactivated_before_worker_claim(api_graph):
    case = _create_case(api_graph, name='Inactive queued actor')
    case_url = f'/api/api-testing/test-cases/{case.pk}/'
    details = api_graph.client.get(case_url)
    assert details.status_code == 200, details.data

    with patch('apps.api_testing.case_tasks.execute_api_case_execution.delay') as dispatch:
        queued = api_graph.client.post(f'{case_url}execute/', {
            'idempotency_key': 'inactive-before-worker',
            'execution_fingerprint': details.data['execution_fingerprint'],
        }, format='json')
    assert queued.status_code == 202, queued.data
    dispatch.assert_called_once()

    execution = ApiCaseExecution.objects.get(pk=queued.data['id'])
    assert execution.status == 'PENDING'
    get_user_model().objects.filter(pk=api_graph.user.pk).update(is_active=False)

    with patch('apps.api_testing.utils.guarded_request', return_value=_response()) as transport:
        outcome = execute_api_case_execution.run(execution.pk, {}, require_snapshot=True)

    execution.refresh_from_db()
    assert outcome['status'] == execution.status == 'FAILED'
    assert execution.request_acceptance_count == 0
    transport.assert_not_called()


@pytest.mark.django_db
def test_queued_case_worker_rechecks_actor_at_outbound_request_boundary(api_graph):
    case = _create_case(api_graph, name='Actor revoked during preparation')
    execution = _execution(api_graph, case)

    def deactivate_actor(url, **kwargs):
        get_user_model().objects.filter(pk=api_graph.user.pk).update(is_active=False)
        return url

    with patch('apps.api_testing.utils.validate_outbound_url', side_effect=deactivate_actor), patch(
        'apps.api_testing.utils.guarded_request', return_value=_response(),
    ) as transport:
        outcome = execute_api_case_execution.run(execution.pk)

    execution.refresh_from_db()
    assert outcome['status'] == execution.status == 'FAILED'
    assert execution.request_acceptance_count == 0
    transport.assert_not_called()


@pytest.mark.django_db
def test_queued_case_worker_rechecks_project_membership_before_transport(api_graph):
    member = get_user_model().objects.create_user(username='r2-revoked-api-member')
    api_graph.project.members.add(member)
    case = _create_case(api_graph, name='Membership revoked during preparation')
    execution = _execution(api_graph, case)
    execution.executed_by = member
    execution.save(update_fields=['executed_by'])

    def revoke_membership(url, **kwargs):
        api_graph.project.members.remove(member)
        return url

    with patch('apps.api_testing.utils.validate_outbound_url', side_effect=revoke_membership), patch(
        'apps.api_testing.utils.guarded_request', return_value=_response(),
    ) as transport:
        outcome = execute_api_case_execution.run(execution.pk)

    execution.refresh_from_db()
    assert outcome['status'] == execution.status == 'FAILED'
    assert execution.request_acceptance_count == 0
    transport.assert_not_called()
