"""Report execution metrics and exports share the selected local-day window."""
import csv
from datetime import timedelta
from io import StringIO

import pytest
from django.urls import include, path
from django.utils import timezone
from rest_framework.test import APIClient

from apps.executions.models import TestPlan as Plan, TestRun as Run, TestRunCase as RunCase
from apps.projects.models import Project
from apps.testcases.models import TestCase as Case
from apps.users.models import User

urlpatterns = [path('api/reports/', include('apps.reports.urls'))]
pytestmark = pytest.mark.django_db


@pytest.fixture
def history(settings):
    settings.ROOT_URLCONF = __name__
    owner = User.objects.create_user(username='window-owner')
    outsider = User.objects.create_user(username='window-outsider')
    project = Project.objects.create(name='Window project', owner=owner)
    private = Project.objects.create(name='Private window project', owner=outsider)
    plan = Plan.objects.create(name='Old active plan', creator=owner, created_at=timezone.now() - timedelta(days=90))
    plan.projects.add(project)
    run = Run.objects.create(name='Old run with current work', project=project, test_plan=plan, assignee=owner, creator=owner)
    for index, (age, status) in enumerate([(3, 'passed'), (10, 'failed'), (20, 'failed'), (40, 'failed'), (-3, 'failed'), (None, 'failed')]):
        case = Case.objects.create(title=f'Window case {index}', project=project, author=owner)
        Case.objects.filter(pk=case.pk).update(created_at=timezone.now() - timedelta(days=age if age is not None else 90))
        RunCase.objects.create(test_run=run, testcase=case, status=status, defects=[] if status == 'passed' else [100 + index], executed_by=owner, executed_at=None if age is None else timezone.now() - timedelta(days=age))
    hidden_case = Case.objects.create(title='Hidden case', project=private, author=outsider)
    hidden = Run.objects.create(name='Hidden', project=private, test_plan=plan, assignee=outsider, creator=outsider)
    RunCase.objects.create(test_run=hidden, testcase=hidden_case, status='failed', executed_at=timezone.now(), defects=[900], executed_by=outsider)
    client = APIClient()
    client.force_authenticate(owner)
    return client, project


@pytest.mark.parametrize('days,failed', [(7, 0), (14, 1), (30, 2)])
def test_report_panels_match_export_window_and_preserve_lifetime_inventory(history, days, failed):
    client, project = history
    params = {'project': project.pk, 'days': days}
    def get(action):
        response = client.get(f'/api/reports/reports/{action}/', params)
        assert response.status_code == 200, response.data
        return response.data
    dashboard = get('dashboard')
    assert dashboard['active_plans'] == 1
    assert dashboard['total_cases'] == 6
    assert dashboard['pass_rate'] == round(100 / (1 + failed), 1)
    assert dashboard['total_defects'] == failed
    states = get('status_distribution')
    assert states['passed'] == 1 and states['failed'] == failed
    assert sum(states.values()) == 1 + failed
    assert sum(item['value'] for item in get('defect_distribution')) == failed
    assert sum(item['fail_count'] for item in get('failed_cases_top')) == failed
    assert sum(item['count'] for item in get('execution_trend')) == 1 + failed
    workload = get('team_workload')
    assert workload == [{'username': 'window-owner', 'execution_count': 1 + failed, 'defect_count': failed}]
    assert get('ai_efficiency')['ai_vs_manual']['manual'] == 1 + failed
    exported = client.get('/api/reports/reports/export/', params)
    assert exported.status_code == 200
    rows = {tuple(row[:2]): row[2] for row in csv.reader(StringIO(exported.content.decode('utf-8-sig'))) if len(row) == 3}
    assert int(rows[('status', 'failed')]) == failed
    assert float(rows[('summary', 'pass_rate_percent')]) == dashboard['pass_rate']


@pytest.mark.parametrize('action', ['dashboard', 'status_distribution', 'defect_distribution', 'failed_cases_top', 'execution_trend', 'team_workload', 'ai_efficiency', 'export'])
def test_all_period_report_endpoints_reject_invalid_days(history, action):
    client, _ = history
    response = client.get(f'/api/reports/reports/{action}/', {'days': 'not-a-range'})
    assert response.status_code == 400
