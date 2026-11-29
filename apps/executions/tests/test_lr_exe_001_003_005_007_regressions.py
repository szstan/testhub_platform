from csv import reader
from datetime import timedelta
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.urls import include, path
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.api_testing.models import ApiProject, Environment, TestSuite as ApiSuite
from apps.defects.models import Defect
from apps.executions.adapters import ApiExecutorAdapter
from apps.executions.models import ExecutionJob, ExecutionSourceBinding, TestPlan, TestRun, TestRunCase
from apps.projects.models import Project
from apps.testcases.models import TestCase
from apps.users.models import User


urlpatterns = [
    path('api/executions/', include('apps.executions.urls')),
    path('api/reports/', include('apps.reports.urls')),
]
pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def isolated_urls(settings):
    settings.ROOT_URLCONF = __name__


@pytest.fixture
def execution_context():
    owner = User.objects.create_user(username='lr-exe-owner', password='pass')
    outsider = User.objects.create_user(username='lr-exe-outsider', password='pass')
    project = Project.objects.create(name='LR execution project', owner=owner)
    native_project = ApiProject.objects.create(
        name='LR native API project', owner=owner,
        project_type='HTTP', status='IN_PROGRESS',
    )
    environment = Environment.objects.create(
        name='staging-native', scope='LOCAL', variables={'base_url': 'https://staging.example'},
        is_active=True, project=native_project, created_by=owner,
    )
    suite = ApiSuite.objects.create(
        project=native_project, name='Orders suite', environment=environment, created_by=owner,
    )
    client = APIClient()
    client.force_authenticate(user=owner)
    return SimpleNamespace(
        owner=owner, outsider=outsider, project=project, native_project=native_project,
        environment=environment, suite=suite, client=client,
    )


def test_scoped_catalog_exposes_native_api_environment_and_create_dispatch_is_idempotent(execution_context):
    ctx = execution_context
    projects = ctx.client.get('/api/executions/source-bindings/catalog/', {'source_type': 'api'})
    assert projects.status_code == 200, projects.data
    assert [item['id'] for item in projects.data['projects']] == [ctx.native_project.pk]

    catalog = ctx.client.get('/api/executions/source-bindings/catalog/', {
        'source_type': 'api', 'source_project_id': ctx.native_project.pk,
    })
    assert catalog.status_code == 200, catalog.data
    source = next(item for item in catalog.data['sources'] if item['id'] == f'api:suite:{ctx.suite.pk}')
    assert source['environment'] == {'id': ctx.environment.pk, 'name': 'staging-native'}

    binding_response = ctx.client.post('/api/executions/source-bindings/', {
        'project': ctx.project.pk,
        'source_type': source['source_type'],
        'source_id': source['id'],
        'source_project_id': str(source['native_project_id']),
        'metadata': {},
    }, format='json')
    assert binding_response.status_code == 201, binding_response.data

    payload = {
        'project': ctx.project.pk,
        'source_type': 'api',
        'source_id': source['id'],
        'trigger': 'manual',
        'priority': 'normal',
    }
    first = ctx.client.post('/api/executions/jobs/', payload, format='json', HTTP_IDEMPOTENCY_KEY='lr-exe-submit-1')
    replay = ctx.client.post('/api/executions/jobs/', payload, format='json', HTTP_IDEMPOTENCY_KEY='lr-exe-submit-1')
    assert first.status_code == 201, first.data
    assert replay.status_code == 200, replay.data
    assert replay.data['id'] == first.data['id']
    assert ExecutionJob.objects.filter(project=ctx.project).count() == 1

    dispatch_calls = []
    adapter = ApiExecutorAdapter(dispatcher=lambda job, attempt: dispatch_calls.append(attempt.pk) or 'mock-dispatch')
    with patch('apps.executions.views.get_executor_adapter', return_value=adapter):
        first_dispatch = ctx.client.post(f"/api/executions/jobs/{first.data['id']}/dispatch/", {}, format='json')
        replay_dispatch = ctx.client.post(f"/api/executions/jobs/{first.data['id']}/dispatch/", {}, format='json')
    assert first_dispatch.status_code == 202, first_dispatch.data
    assert replay_dispatch.status_code == 202, replay_dispatch.data
    assert first_dispatch.data['receipt']['attempt_id'] == replay_dispatch.data['receipt']['attempt_id']
    assert dispatch_calls == [first_dispatch.data['receipt']['attempt_id']]


def test_catalog_hides_native_projects_the_actor_cannot_access(execution_context):
    ctx = execution_context
    outsider_client = APIClient()
    outsider_client.force_authenticate(user=ctx.outsider)
    response = outsider_client.get('/api/executions/source-bindings/catalog/', {'source_type': 'api'})
    assert response.status_code == 200
    assert response.data['projects'] == []


def test_missing_executor_route_is_returned_as_unsupported_not_queued(execution_context):
    ctx = execution_context
    binding = ExecutionSourceBinding.objects.create(
        project=ctx.project, source_type='api', source_id=f'api:suite:{ctx.suite.pk}',
        source_project_id=str(ctx.native_project.pk), created_by=ctx.owner,
    )
    response = ctx.client.get(f'/api/executions/source-bindings/{binding.pk}/')
    assert response.data['route_configured'] is False
    assert response.data['executor_status'] == 'unsupported'

    job = ExecutionJob.objects.create(
        project=ctx.project, source_type='api', source_id=binding.source_id,
        requested_by=ctx.owner,
    )
    with override_settings(EXECUTION_DISPATCH_ROUTES={}):
        dispatched = ctx.client.post(f'/api/executions/jobs/{job.pk}/dispatch/', {}, format='json')
    assert dispatched.status_code == 409, dispatched.data
    assert dispatched.data['receipt']['supported'] is False
    assert dispatched.data['receipt']['status'] == 'unsupported'
    job.refresh_from_db()
    assert job.status == 'unsupported'


def test_api_suite_execution_uses_its_native_environment():
    from apps.executions.source_workers import _api_execute

    source = SimpleNamespace(environment=SimpleNamespace(pk=9, name='native'))
    actor = SimpleNamespace(pk=1)
    with patch('apps.api_testing.utils.execute_test_suite', return_value={'success': True}) as execute:
        success, result = _api_execute(source, SimpleNamespace(kind='suite'), actor)
    assert success is True
    assert result['success'] is True
    assert execute.call_args.args[:3] == (source, source.environment, actor)


def test_sparse_run_case_update_preserves_actual_result_and_defects_and_validates_new_links(execution_context):
    ctx = execution_context
    case = TestCase.objects.create(project=ctx.project, author=ctx.owner, title='Case', expected_result='ok')
    plan = TestPlan.objects.create(name='Run plan', creator=ctx.owner)
    plan.projects.add(ctx.project)
    run = TestRun.objects.create(
        name='Run', test_plan=plan, project=ctx.project, assignee=ctx.owner, creator=ctx.owner,
    )
    first_defect = Defect.objects.create(title='First defect', project=ctx.project, reporter=ctx.owner)
    second_defect = Defect.objects.create(title='Second defect', project=ctx.project, reporter=ctx.owner)
    foreign_project = Project.objects.create(name='Foreign defect project', owner=ctx.outsider)
    foreign_defect = Defect.objects.create(title='Foreign defect', project=foreign_project, reporter=ctx.outsider)
    row = TestRunCase.objects.create(
        test_run=run, testcase=case, actual_result='Observed before update', defects=[first_defect.pk],
    )

    response = ctx.client.patch(
        f'/api/executions/run_cases/{row.pk}/update_status/',
        {'status': 'failed', 'comments': 'status-only save'}, format='json',
    )
    assert response.status_code == 200, response.data
    row.refresh_from_db()
    assert row.actual_result == 'Observed before update'
    assert row.defects == [first_defect.pk]
    assert row.history.order_by('-pk').first().actual_result == 'Observed before update'
    assert row.history.order_by('-pk').first().defects == [first_defect.pk]

    invalid = ctx.client.patch(
        f'/api/executions/run_cases/{row.pk}/update_status/',
        {'status': 'failed', 'defects': [foreign_defect.pk]}, format='json',
    )
    assert invalid.status_code == 400, invalid.data
    for invalid_id in (True, -1, '9' * 100, 2**63):
        malformed = ctx.client.patch(
            f'/api/executions/run_cases/{row.pk}/update_status/',
            {'status': 'failed', 'defects': [invalid_id]}, format='json',
        )
        assert malformed.status_code == 400, malformed.data
    row.refresh_from_db()
    assert row.defects == [first_defect.pk]
    assert row.actual_result == 'Observed before update'

    valid = ctx.client.patch(
        f'/api/executions/run_cases/{row.pk}/update_status/',
        {'status': 'failed', 'actual_result': 'Observed after update', 'defects': [second_defect.pk]},
        format='json',
    )
    assert valid.status_code == 200, valid.data
    assert valid.data['actual_result'] == 'Observed after update'
    assert valid.data['defects'] == [second_defect.pk]


def test_report_export_is_bounded_scoped_csv_for_selected_project_and_days(execution_context):
    ctx = execution_context
    case = TestCase.objects.create(project=ctx.project, author=ctx.owner, title='Exported case', expected_result='ok')
    plan = TestPlan.objects.create(name='Export plan', creator=ctx.owner)
    plan.projects.add(ctx.project)
    run = TestRun.objects.create(
        name='Export run', test_plan=plan, project=ctx.project, assignee=ctx.owner, creator=ctx.owner,
    )
    TestRunCase.objects.create(
        test_run=run, testcase=case, status='failed', executed_by=ctx.owner,
        executed_at=timezone.now(), actual_result='Expected CSV row', defects=[],
    )
    for title, executed_at in (
        ('Outside requested days', timezone.now() - timedelta(days=20)),
        ('Undated result', None),
    ):
        excluded_case = TestCase.objects.create(project=ctx.project, author=ctx.owner, title=title)
        TestRunCase.objects.create(
            test_run=run, testcase=excluded_case, status='failed', executed_by=ctx.owner,
            executed_at=executed_at,
        )

    response = ctx.client.get('/api/reports/reports/export/', {'project': ctx.project.pk, 'days': 7})
    assert response.status_code == 200, response.data
    assert response['Content-Type'].startswith('text/csv')
    assert 'attachment;' in response['Content-Disposition']
    rows = list(reader(StringIO(response.content.decode('utf-8-sig'))))
    assert ['filter', 'project_id', str(ctx.project.pk)] in rows
    assert ['filter', 'days', '7'] in rows
    assert any(row[:2] == ['status', 'failed'] and row[2] == '1' for row in rows)
    assert any('Exported case' in cell for row in rows for cell in row)
    assert not any('Outside requested days' in cell or 'Undated result' in cell for row in rows for cell in row)

    outsider_client = APIClient()
    outsider_client.force_authenticate(user=ctx.outsider)
    denied = outsider_client.get('/api/reports/reports/export/', {'project': ctx.project.pk, 'days': 7})
    assert denied.status_code == 404


def test_report_export_rejects_unbounded_days(execution_context):
    for days in (367, '9' * 100):
        response = execution_context.client.get('/api/reports/reports/export/', {'days': days})
        assert response.status_code == 400
        assert 'days' in response.data
    for project in ('9' * 100, '9999999999999999999', 0):
        response = execution_context.client.get('/api/reports/reports/export/', {'project': project})
        assert response.status_code == 400
        assert 'project' in response.data
