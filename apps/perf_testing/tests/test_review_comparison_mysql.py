"""Exercise the production comparison budget with genuine backend compilers."""
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.db.backends.mysql.base import DatabaseWrapper
from django.db.models import QuerySet
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.exceptions import ValidationError

from apps.perf_testing.models import PerfExecution, PerfProject, PerfScenario
from apps.perf_testing.services import compare_report


class ComparisonDatabaseCompatibilityTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='comparison-sql-owner')
        self.project = PerfProject.objects.create(name='SQL comparison', owner=self.user)
        self.scenario = PerfScenario.objects.create(
            project=self.project, name='SQL scenario', created_by=self.user,
        )
        self.runs = [PerfExecution.objects.create(
            project=self.project, scenario=self.scenario,
            execution_no=f'comparison-sql-{index}', status='COMPLETED',
            executed_by=self.user, load_snapshot={'payload': 'x' * 200},
        ) for index in range(2)]

    @staticmethod
    def offline_mysql(version):
        database = DatabaseWrapper({
            'ENGINE': 'django.db.backends.mysql', 'NAME': '', 'USER': '',
            'PASSWORD': '', 'HOST': '', 'PORT': '', 'OPTIONS': {},
            'TIME_ZONE': None, 'CONN_MAX_AGE': 0, 'AUTOCOMMIT': True,
        }, alias='offline_comparison_sql')
        # Supply server capabilities without ever opening a network connection.
        database.mysql_server_data = {
            'version': version, 'sql_mode': 'STRICT_TRANS_TABLES',
            'default_storage_engine': 'InnoDB', 'sql_auto_is_null': False,
            'lower_case_table_names': False, 'has_zoneinfo_database': True,
        }
        return database

    def test_actual_budget_expression_compiles_for_mysql_and_mariadb(self):
        aggregate = QuerySet.aggregate
        captured = {}

        def capture_production_aggregate(queryset, *args, **kwargs):
            if queryset.model is PerfExecution and 'total' in kwargs:
                for version in ('8.0.36', '10.11.8-MariaDB'):
                    database = self.offline_mysql(version)
                    with patch.object(database, 'get_new_connection',
                                      side_effect=AssertionError('Compilation must remain offline')):
                        expression = kwargs['total'].resolve_expression(queryset.query)
                        captured[version] = queryset.query.get_compiler(
                            connection=database,
                        ).compile(expression)
                    self.assertIsNone(database.connection)
            return aggregate(queryset, *args, **kwargs)

        with patch.object(QuerySet, 'aggregate', new=capture_production_aggregate):
            snapshot = compare_report.build_snapshot(self.runs)
        self.assertEqual(len(snapshot['executions']), 2)
        self.assertEqual(set(captured), {'8.0.36', '10.11.8-MariaDB'})
        for version, (sql, params) in captured.items():
            with self.subTest(server=version):
                self.assertIn('SUM(CHAR_LENGTH(CAST(', sql.upper())
                self.assertIn(' AS CHAR)', sql.upper())
                self.assertNotIn('LONGTEXT', sql.upper())
                self.assertNotRegex(sql.upper(), r'AS CHAR\s*\(')
                self.assertEqual(params, [])

    def test_combined_json_budget_rejects_before_fetching_deferred_json(self):
        # Each JSON value is under 350 characters, but their sum exceeds it.
        with patch.object(compare_report, 'MAX_COMPARISON_LOAD_CHARS', 350):
            with CaptureQueriesContext(connection) as queries:
                with self.assertRaises(ValidationError):
                    compare_report.build_snapshot(self.runs)
        selects = [row['sql'] for row in queries if row['sql'].lstrip().upper().startswith('SELECT')]
        self.assertEqual(len(selects), 1, selects)
        self.assertIn('SUM(', selects[0].upper())
        self.assertIn('load_snapshot', selects[0])

    def test_long_json_is_not_truncated_to_a_short_character_field(self):
        self.runs[0].load_snapshot = {'payload': 'x' * 2000}
        self.runs[0].save(update_fields=['load_snapshot'])
        with patch.object(compare_report, 'MAX_COMPARISON_LOAD_CHARS', 1000):
            with self.assertRaises(ValidationError):
                compare_report.build_snapshot(self.runs)
