from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.perf_testing.models import (
    PerfComparisonReport, PerfExecution, PerfProject, PerfRequestStat, PerfScenario,
)
from apps.perf_testing.services import compare_report


class ComparisonWorksetTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='comparison-budget-owner')
        self.project = PerfProject.objects.create(name='Bounded comparison', owner=self.user)
        self.scenario = PerfScenario.objects.create(
            project=self.project, name='Scenario', created_by=self.user)
        self.runs = [PerfExecution.objects.create(
            project=self.project, scenario=self.scenario, execution_no=f'bounded-{index}',
            status='COMPLETED', executed_by=self.user, summary={'tps': index + 1},
        ) for index in range(6)]
        self.ids = [row.pk for row in self.runs[:2]]
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def compare(self, ids=None, saved=False):
        ids = self.ids if ids is None else ids
        if saved:
            return self.client.post('/api/perf-testing/comparison-reports/',
                                    {'execution_ids': ids}, format='json')
        return self.client.get('/api/perf-testing/executions/compare/',
                               {'ids': ','.join(map(str, ids))})

    def test_six_ids_rejected_before_snapshot_or_sql_workset(self):
        for saved in (False, True):
            with self.subTest(saved=saved), patch.object(compare_report, 'build_snapshot') as build:
                response = self.compare([row.pk for row in self.runs], saved=saved)
                self.assertEqual(response.status_code, 400, response.data)
                build.assert_not_called()
        self.assertFalse(PerfComparisonReport.objects.exists())

    def test_malformed_id_arrays_fail_as_400_not_500(self):
        for ids in ('1,2', {'one': 1}, [True, self.ids[1]], [1.5, self.ids[1]],
                    [[self.ids[0]], self.ids[1]], ['9' * 1000, self.ids[1]],
                    [-1, self.ids[1]], ['bad', *self.ids]):
            with self.subTest(ids_type=type(ids).__name__):
                response = self.client.post('/api/perf-testing/comparison-reports/',
                                            {'execution_ids': ids}, format='json')
                self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(PerfComparisonReport.objects.exists())

    def test_service_cannot_bypass_execution_count_admission(self):
        with self.assertNumQueries(0), self.assertRaises(ValidationError):
            compare_report.build_snapshot(iter(self.runs))

    def test_stat_row_budget_rejects_before_loading_samples_and_saving_report(self):
        PerfRequestStat.objects.bulk_create([
            PerfRequestStat(execution=self.runs[0], step_name=f'step-{index}')
            for index in range(4)
        ])
        with patch.object(compare_report, 'MAX_COMPARISON_STAT_ROWS', 3), patch(
            'apps.perf_testing.services.metrics.query_downsampled_points_by_partition'
        ) as sample_query:
            for saved in (False, True):
                with self.subTest(saved=saved), CaptureQueriesContext(connection) as queries:
                    response = self.compare(saved=saved)
                    self.assertEqual(response.status_code, 400, response.data)
                stat_selects = [entry['sql'] for entry in queries
                                if 'perf_request_stats' in entry['sql']]
                self.assertTrue(any('LIMIT 4' in sql for sql in stat_selects), stat_selects)
            sample_query.assert_not_called()
        self.assertFalse(PerfComparisonReport.objects.exists())

    def test_matrix_budget_counts_empty_cells_across_executions(self):
        PerfRequestStat.objects.bulk_create([
            PerfRequestStat(execution=self.runs[0], step_name=f'step-{index}')
            for index in range(3)
        ])
        with patch.object(compare_report, 'MAX_COMPARISON_MATRIX_CELLS', 5):
            for saved in (False, True):
                self.assertEqual(self.compare(saved=saved).status_code, 400)
        self.assertFalse(PerfComparisonReport.objects.exists())

    def test_load_json_budget_checked_in_sql_before_deferred_field_fetch(self):
        self.runs[0].load_snapshot = {'large': 'x' * 500}
        self.runs[0].save(update_fields=['load_snapshot'])
        with patch.object(compare_report, 'MAX_COMPARISON_LOAD_CHARS', 128):
            with CaptureQueriesContext(connection) as queries:
                response = self.compare(saved=True)
            self.assertEqual(response.status_code, 400, response.data)
        selects = [entry['sql'] for entry in queries if 'SELECT' in entry['sql']]
        self.assertTrue(any('LENGTH(CAST(' in sql for sql in selects), selects)
        self.assertFalse(any('"perf_executions"."id", "perf_executions"."load_snapshot"'
                             in sql for sql in selects), selects)
        self.assertFalse(PerfComparisonReport.objects.exists())

    def test_final_snapshot_byte_budget_rejects_without_partial_report(self):
        with patch.object(compare_report, 'MAX_COMPARISON_SNAPSHOT_BYTES', 128):
            for saved in (False, True):
                self.assertEqual(self.compare(saved=saved).status_code, 400)
        self.assertFalse(PerfComparisonReport.objects.exists())

    def test_normal_snapshot_retains_order_dedup_reference_and_load_data(self):
        self.runs[1].load_snapshot = {'threads': 8}
        self.runs[1].save(update_fields=['load_snapshot'])
        response = self.client.post('/api/perf-testing/comparison-reports/', {
            'execution_ids': [str(self.ids[1]), self.ids[0], self.ids[1]],
            'reference_execution_id': self.ids[0],
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        report = PerfComparisonReport.objects.get(pk=response.data['id'])
        self.assertEqual(report.execution_ids, list(reversed(self.ids)))
        self.assertEqual(report.reference_execution_id, self.ids[0])
        self.assertEqual(report.snapshot['executions'][0]['load_snapshot'], {'threads': 8})
        self.assertEqual(report.snapshot['executions'][0]['delta_pct']['tps'], 100.0)

    def test_project_acl_still_rejects_foreign_execution(self):
        outsider = get_user_model().objects.create_user(username='comparison-budget-outsider')
        project = PerfProject.objects.create(name='Private', owner=outsider)
        scenario = PerfScenario.objects.create(project=project, name='Private', created_by=outsider)
        execution = PerfExecution.objects.create(
            project=project, scenario=scenario, execution_no='private-comparison',
            status='COMPLETED', executed_by=outsider)
        for saved in (False, True):
            self.assertEqual(self.compare([self.ids[0], execution.pk], saved=saved).status_code, 404)
        self.assertFalse(PerfComparisonReport.objects.exists())
