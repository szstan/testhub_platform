"""Plan synchronization versus result submission; SQLite cannot prove row locking."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch

import pytest
from django.db import connection, connections
from rest_framework.test import APIClient

from apps.executions.tests.test_comprehensive_plan_history import context, History, RunCase
from apps.executions.views import TestPlanViewSet as PlanView
from apps.reports.models import TestReport as Report

pytestmark = pytest.mark.django_db


def edit(data, change):
    return data['client'].patch(f"/api/executions/plans/{data['plan'].pk}/", {
        'description': 'edited', **change,
    }, format='json')


def record(data, client):
    return client.patch(f"/api/executions/run_cases/{data['row'].pk}/", {
        'status': 'failed', 'actual_result': 'concurrent evidence',
    }, format='json')


@pytest.mark.parametrize('change', [{'testcases': []}, {'projects': []}])
def test_new_result_after_initial_run_check_prevents_removal(context, change):
    # Same-transaction injection exercises the final guard, not DB concurrency.
    initial = PlanView._ensure_plan_results_retained
    saves = []

    def inject(*args):
        initial(*args)
        saves.append(record(context, context['client']).status_code)
        assert History.objects.filter(run_case=context['row']).count() == 1

    with patch.object(PlanView, '_ensure_plan_results_retained', inject):
        response = edit(context, change)
    assert saves == [200]
    assert response.status_code == 400 and 'testcases' in response.data
    context['row'].refresh_from_db()
    context['plan'].refresh_from_db()
    assert context['plan'].description == 'Original description'
    assert context['row'].status == 'untested'  # Nested write rolls back with edit.


def test_report_alone_protects_removed_project_run(context):
    report = Report.objects.create(project=context['project'], execution=context['run'],
                                   generated_by=context['owner'], name='Audit report')
    assert edit(context, {'projects': []}).status_code == 400
    report.refresh_from_db()
    assert report.execution_id == context['run'].pk


@pytest.mark.django_db(transaction=True)
def test_separate_writer_cannot_save_into_plan_removal(context):
    if not connection.features.has_select_for_update:
        pytest.skip('Requires a database with row locks and two independent connections')
    writer_lock_attempted = Event()
    initial = PlanView._ensure_plan_results_retained
    writes = []

    def write_result():
        def observe(execute, sql, params, many, ctx):
            if 'FOR UPDATE' in sql.upper():
                writer_lock_attempted.set()
            return execute(sql, params, many, ctx)

        try:
            client = APIClient()
            client.force_authenticate(context['owner'])
            with connection.execute_wrapper(observe):
                return record(context, client).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        def race(*args):
            initial(*args)
            writes.append(pool.submit(write_result))
            assert writer_lock_attempted.wait(10), 'writer never reached row locking'

        with patch.object(PlanView, '_ensure_plan_results_retained', race):
            response = edit(context, {'testcases': []})
        assert response.status_code == 200
        assert writes[0].result(timeout=10) == 404
    assert not RunCase.objects.filter(pk=context['row'].pk).exists()
