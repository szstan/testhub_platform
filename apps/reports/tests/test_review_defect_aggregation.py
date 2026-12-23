from types import SimpleNamespace

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import include, path
from django.utils import timezone
from rest_framework.test import APIClient

from apps.executions.models import TestPlan, TestRun, TestRunCase
from apps.projects.models import Project
from apps.reports.views import JsonArrayLength
from apps.testcases.models import TestCase
from apps.users.models import User


urlpatterns = [path('api/reports/', include('apps.reports.urls'))]
pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def isolated_urls(settings):
    settings.ROOT_URLCONF = __name__


def test_dashboard_aggregates_only_json_arrays_in_database_and_keeps_acl():
    owner = User.objects.create_user(username='review-defect-owner')
    project = Project.objects.create(name='Visible defect project', owner=owner)
    plan = TestPlan.objects.create(name='Visible defect plan', creator=owner)
    plan.projects.add(project)
    case = TestCase.objects.create(
        project=project, author=owner, title='Visible report case', expected_result='ok',
    )
    run = TestRun.objects.create(
        name='Visible report run', test_plan=plan, project=project,
        assignee=owner, creator=owner,
    )
    TestRunCase.objects.create(
        test_run=run, testcase=case, status='failed', executed_at=timezone.now(), defects=[1, 2, 3],
    )
    for index, value in enumerate(({'not': 'an array'}, 'text', 7), start=1):
        non_array_case = TestCase.objects.create(
            project=project,
            author=owner,
            title=f'Non-array defect case {index}',
            expected_result='ok',
        )
        TestRunCase.objects.create(
            test_run=run,
            testcase=non_array_case,
            status='failed',
            executed_at=timezone.now(),
            defects=value,
        )

    outsider = User.objects.create_user(username='review-defect-outsider')
    hidden_project = Project.objects.create(name='Hidden defect project', owner=outsider)
    hidden_case = TestCase.objects.create(
        project=hidden_project, author=outsider, title='Hidden report case', expected_result='ok',
    )
    hidden_run = TestRun.objects.create(
        name='Hidden report run', test_plan=plan, project=hidden_project,
        assignee=outsider, creator=outsider,
    )
    TestRunCase.objects.create(
        test_run=hidden_run, testcase=hidden_case, status='failed',
        executed_at=timezone.now(), defects=[8, 9, 10, 11],
    )

    client = APIClient()
    client.force_authenticate(owner)
    with CaptureQueriesContext(connection) as queries:
        response = client.get('/api/reports/reports/dashboard/')

    assert response.status_code == 200, response.data
    assert response.data['total_defects'] == 3
    array_length_function = 'JSON_LENGTH' if connection.vendor == 'mysql' else 'JSON_ARRAY_LENGTH'
    defect_queries = [
        query['sql'] for query in queries
        if array_length_function in query['sql'].upper() and 'TEST_RUN_CASES' in query['sql'].upper()
    ]
    assert len(defect_queries) == 1
    assert 'SUM(' in defect_queries[0].upper()
    assert 'JSON_TYPE(' in defect_queries[0].upper()
    assert not any(
        'SELECT "TEST_RUN_CASES"."DEFECTS"' in query['sql'].upper()
        for query in queries
    )


def test_mysql_json_aggregation_expression_guards_non_arrays():
    query = TestRunCase.objects.all().query
    expression = JsonArrayLength('defects').resolve_expression(query)
    compiler = query.get_compiler(connection=connection)
    sql, params = expression.as_sql(compiler, SimpleNamespace(vendor='mysql'))

    assert "JSON_TYPE(" in sql
    assert "= 'ARRAY'" in sql
    assert 'JSON_LENGTH(' in sql
    assert params == []
