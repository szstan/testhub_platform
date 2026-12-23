from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.perf_testing.models import (
    PerfBaseline,
    PerfExecution,
    PerfMetricSample,
    PerfProject,
    PerfScenario,
)
from apps.perf_testing.services.performance_window import (
    OBSERVABILITY_KEY,
    build_regression_window_analysis,
    environment_fingerprint,
    persist_execution_observability,
)

User = get_user_model()


class PerformanceRegressionWindowTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='perf-window-test', password='test')
        self.project = PerfProject.objects.create(name='Regression window project', owner=self.user)
        self.scenario = PerfScenario.objects.create(
            project=self.project,
            name='Checkout scenario',
            created_by=self.user,
            env_config={
                'base_url': 'https://staging.example.test/api',
                'headers': {'X-Test-Environment': 'staging'},
                'verify_ssl': True,
            },
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.start_time = timezone.now().replace(microsecond=0) - timedelta(minutes=3)

    def _execution(self, execution_no, fingerprint, summary=None, start_time=None):
        metadata = {}
        if fingerprint is not None:
            metadata['environment_fingerprint'] = fingerprint
        return PerfExecution.objects.create(
            scenario=self.scenario,
            project=self.project,
            execution_no=execution_no,
            status='COMPLETED',
            start_time=start_time or self.start_time,
            end_time=(start_time or self.start_time) + timedelta(seconds=40),
            summary=summary or {},
            load_snapshot={
                'model': 'CONCURRENCY',
                '_planned_duration': 40,
                OBSERVABILITY_KEY: {**metadata, 'sample_interval': 10},
            },
        )

    def _baseline(self, execution, metrics=None):
        return PerfBaseline.objects.create(
            scenario=self.scenario,
            execution=execution,
            metrics=metrics or {
                'avg_rt': 100,
                'p95_rt': 200,
                'p99_rt': 300,
                'tps': 100,
            },
            tolerance={'rt_degrade_pct': 20, 'tps_degrade_pct': 15},
        )

    def test_comparable_run_returns_real_threshold_windows_and_local_samples(self):
        environment = environment_fingerprint(self.scenario.env_config, [
            {'enabled': True, 'url': '/checkout'},
        ])
        baseline = self._execution('PERF-BASE-WINDOW', environment, {
            'avg_rt': 100, 'p95_rt': 200, 'p99_rt': 300, 'tps': 100,
        })
        current = self._execution('PERF-CURRENT-WINDOW', environment, {
            'avg_rt': 130, 'p95_rt': 250, 'p99_rt': 300, 'tps': 80,
        })
        self._baseline(baseline)
        PerfMetricSample.objects.bulk_create([
            PerfMetricSample(execution=current, ts_offset=0, avg_rt=100, p95_rt=200,
                             p99_rt=300, tps=100, cpu_percent=20, memory_mb=64),
            # The 20% P95 increase is exactly at the threshold and must not breach it.
            PerfMetricSample(execution=current, ts_offset=10, avg_rt=125, p95_rt=240,
                             p99_rt=300, tps=80, cpu_percent=45, memory_mb=70),
            PerfMetricSample(execution=current, ts_offset=20, avg_rt=140, p95_rt=250,
                             p99_rt=300, tps=80, cpu_percent=50, memory_mb=72),
            PerfMetricSample(execution=current, ts_offset=30, avg_rt=100, p95_rt=200,
                             p99_rt=300, tps=100, cpu_percent=25, memory_mb=65),
        ])

        response = self.client.get(
            f'/api/perf-testing/executions/{current.id}/regression-windows/')

        self.assertEqual(response.status_code, 200, response.data)
        analysis = response.data
        self.assertEqual(analysis['environment']['status'], 'same')
        self.assertEqual(analysis['evaluation_status'], 'evaluated')
        self.assertEqual(analysis['sample_total'], 4)
        windows = {window['metric']: window for window in analysis['windows']}
        self.assertEqual(set(windows), {'avg_rt', 'p95_rt', 'tps'})
        self.assertEqual((windows['avg_rt']['start_offset'], windows['avg_rt']['end_offset']), (10, 20))
        self.assertEqual(windows['avg_rt']['tolerance_pct'], 20)
        self.assertEqual(windows['avg_rt']['worst_change_pct'], 40)
        self.assertEqual(windows['avg_rt']['sample_count'], 2)
        self.assertEqual(windows['p95_rt']['start_offset'], 20)
        self.assertEqual(windows['tps']['worst_change_pct'], -20)
        self.assertEqual(windows['avg_rt']['monitor_samples'][0]['cpu_percent'], 45)
        self.assertEqual(windows['avg_rt']['monitor_samples'][0]['memory_mb'], 70)
        self.assertIn((self.start_time + timedelta(seconds=10)).isoformat(), windows['avg_rt']['copy_text'])

        compare = self.client.get(
            f'/api/perf-testing/baselines/compare/?execution_id={current.id}')
        self.assertEqual(compare.status_code, 200, compare.data)
        self.assertTrue(compare.data['comparable'])
        self.assertTrue(compare.data['degraded'])

    def test_precise_breach_and_incomplete_execution_are_not_reported_as_healthy(self):
        baseline = self._execution('PERF-PRECISION-REF', 'stable')
        self._baseline(baseline, {'avg_rt': 100})
        current = self._execution('PERF-PRECISION-CUR', 'stable', {'avg_rt': 120.001})
        compare = '/api/perf-testing/baselines/compare/'
        self.assertTrue(self.client.get(compare, {'execution_id': current.pk}).data['degraded'])
        self.assertIsNone(self.client.get(compare, {'execution_id': baseline.pk}).data['degraded'])
        current.status = 'RUNNING'
        current.save(update_fields=['status'])
        self.assertIsNone(self.client.get(compare, {'execution_id': current.pk}).data['degraded'])
        self.assertEqual(self.client.get(compare, {'execution_id': 'x'}).status_code, 400)

    def test_many_windows_are_counted_but_payload_is_bounded(self):
        baseline = self._execution('PERF-BOUNDED-REF', 'stable')
        self._baseline(baseline, {'avg_rt': 100})
        current = self._execution('PERF-BOUNDED-CUR', 'stable')
        PerfMetricSample.objects.bulk_create([
            PerfMetricSample(execution=current, ts_offset=i, avg_rt=140 if i % 2 == 0 else 100)
            for i in range(202)
        ])
        response = self.client.get(f'/api/perf-testing/executions/{current.pk}/regression-windows/')
        self.assertEqual(response.data['window_count'], 101)
        self.assertTrue(response.data['windows_truncated'])
        self.assertEqual(len(response.data['windows']), 100)

    def test_different_environments_keep_numeric_change_unverified(self):
        baseline = self._execution('PERF-BASE-DIFFERENT', 'environment-one')
        current = self._execution('PERF-CURRENT-DIFFERENT', 'environment-two', {
            'avg_rt': 500, 'p95_rt': 500, 'p99_rt': 500, 'tps': 1,
        })
        self._baseline(baseline)
        PerfMetricSample.objects.create(execution=current, ts_offset=5, avg_rt=500, tps=1)

        windows = self.client.get(
            f'/api/perf-testing/executions/{current.id}/regression-windows/')
        compare = self.client.get(
            f'/api/perf-testing/baselines/compare/?execution_id={current.id}')

        self.assertEqual(windows.data['environment']['status'], 'different')
        self.assertEqual(windows.data['evaluation_status'], 'environment_different')
        self.assertEqual(windows.data['windows'], [])
        self.assertFalse(compare.data['comparable'])
        self.assertIsNone(compare.data['degraded'])
        self.assertTrue(all(item['degraded'] is None for item in compare.data['items']))

    def test_legacy_environment_and_missing_samples_are_explicitly_unknown(self):
        baseline = self._execution('PERF-BASE-LEGACY', None)
        current = self._execution('PERF-CURRENT-LEGACY', 'current-environment')
        self._baseline(baseline)

        legacy = self.client.get(
            f'/api/perf-testing/executions/{current.id}/regression-windows/')
        self.assertEqual(legacy.data['environment']['status'], 'unknown')
        self.assertEqual(legacy.data['evaluation_status'], 'environment_unknown')
        self.assertEqual(legacy.data['windows'], [])

        # Give the old baseline a fingerprint so the remaining missing evidence is the
        # local sample set, not environment identity.
        baseline.load_snapshot[OBSERVABILITY_KEY]['environment_fingerprint'] = 'current-environment'
        baseline.save(update_fields=['load_snapshot'])
        missing_samples = self.client.get(
            f'/api/perf-testing/executions/{current.id}/regression-windows/')
        self.assertEqual(missing_samples.data['environment']['status'], 'same')
        self.assertEqual(missing_samples.data['evaluation_status'], 'no_samples')
        self.assertEqual(missing_samples.data['sample_total'], 0)
        self.assertEqual(missing_samples.data['windows'], [])

    def test_missing_baseline_metrics_are_not_reported_as_non_degraded(self):
        environment = environment_fingerprint(self.scenario.env_config, [{'url': '/checkout'}])
        baseline_execution = self._execution('PERF-BASE-NO-METRICS', environment)
        current = self._execution('PERF-CURRENT-NO-METRICS', environment)
        PerfBaseline.objects.create(
            scenario=self.scenario, execution=baseline_execution, metrics={}, tolerance={})
        PerfMetricSample.objects.create(execution=current, ts_offset=5, avg_rt=500, tps=1)

        windows = self.client.get(
            f'/api/perf-testing/executions/{current.id}/regression-windows/')
        compare = self.client.get(
            f'/api/perf-testing/baselines/compare/?execution_id={current.id}')

        self.assertEqual(windows.data['evaluation_status'], 'no_baseline_metrics')
        self.assertEqual(windows.data['sample_total'], 1)
        self.assertEqual(windows.data['unavailable_metrics'], ['avg_rt', 'p95_rt', 'p99_rt', 'tps'])
        self.assertEqual(compare.data['evaluation_status'], 'no_baseline_metrics')
        self.assertIsNone(compare.data['degraded'])

    def test_environment_fingerprint_is_keyed_and_configuration_sensitive(self):
        first = environment_fingerprint(self.scenario.env_config, [{'url': '/checkout'}])
        changed_config = {**self.scenario.env_config, 'base_url': 'https://prod.example.test/api'}
        second = environment_fingerprint(changed_config, [{'url': '/checkout'}])

        self.assertTrue(first)
        self.assertNotEqual(first, second)
        self.assertNotIn('staging', first)
        self.assertEqual(
            environment_fingerprint({}, [{'url': 'https://checkout.example.test/path'}]),
            environment_fingerprint({}, [{'url': 'https://checkout.example.test/another-path'}]),
        )
        self.assertIsNone(environment_fingerprint({}, [{'url': '/checkout'}]))

    def test_execution_detail_does_not_expose_private_observability_metadata(self):
        fingerprint = environment_fingerprint(self.scenario.env_config, [{'url': '/checkout'}])
        execution = self._execution('PERF-DETAIL-METADATA', fingerprint)

        response = self.client.get(f'/api/perf-testing/executions/{execution.id}/')

        self.assertEqual(response.status_code, 200, response.data)
        self.assertNotIn(OBSERVABILITY_KEY, response.data['load_snapshot'])

    def test_execution_observability_persists_only_keyed_environment_identity(self):
        execution = self._execution('PERF-OBSERVABILITY-PERSIST', None)
        configuration = {
            'base_url': 'https://staging.example.test/api',
            'headers': {'X-Context': 'private-fixture-value'},
        }

        metadata = persist_execution_observability(
            execution, configuration, [{'enabled': True, 'url': '/checkout'}], 5)
        execution.refresh_from_db()

        self.assertTrue(metadata['environment_fingerprint'])
        self.assertEqual(metadata['sample_interval'], 5)
        self.assertEqual(execution.load_snapshot[OBSERVABILITY_KEY], metadata)
        self.assertNotIn('private-fixture-value', str(execution.load_snapshot))
