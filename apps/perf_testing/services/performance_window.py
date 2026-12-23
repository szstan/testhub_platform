"""Regression windows derived from existing performance baselines and samples.

The execution snapshot stores only an opaque, keyed environment fingerprint. It
never stores environment headers or variables as part of this observability
metadata. Old runs without a fingerprint remain explicitly incomparable.
"""
from collections import deque
from datetime import timedelta
import json
import math
from urllib.parse import urlsplit

from django.utils.crypto import salted_hmac

from ..models import PerfBaseline, PerfMetricSample

OBSERVABILITY_KEY = '_perf_observability'
ENV_FINGERPRINT_KEY = 'environment_fingerprint'
SAMPLE_INTERVAL_KEY = 'sample_interval'
MAX_WINDOW_SAMPLE_HEAD = 60
MAX_WINDOW_SAMPLE_TAIL = 60
MAX_WINDOWS = 100

REGRESSION_METRICS = (
    ('avg_rt', '平均响应时间', 'lower_better', 'rt_degrade_pct'),
    ('p95_rt', 'P95 响应时间', 'lower_better', 'rt_degrade_pct'),
    ('p99_rt', 'P99 响应时间', 'lower_better', 'rt_degrade_pct'),
    ('tps', 'TPS', 'higher_better', 'tps_degrade_pct'),
)
MONITOR_FIELDS = (
    'active_users', 'tps', 'avg_rt', 'p90_rt', 'p95_rt', 'p99_rt',
    'error_rate', 'total_requests', 'cpu_percent', 'memory_mb',
)


def _absolute_origin(value):
    try:
        parsed = urlsplit(str(value or '').strip())
        if parsed.scheme.lower() not in ('http', 'https') or not parsed.hostname:
            return None
        port = parsed.port
    except (TypeError, ValueError):
        return None
    scheme = parsed.scheme.lower()
    host = parsed.hostname.lower()
    default_port = 443 if scheme == 'https' else 80
    return f'{scheme}://{host}' + (f':{port}' if port and port != default_port else '')


def environment_fingerprint(env_config, steps_snapshot):
    """Return a keyed fingerprint when an effective target can be identified."""
    config = env_config if isinstance(env_config, dict) else {}
    base_url = str(config.get('base_url') or '').strip()
    origins = set()
    base_origin = _absolute_origin(base_url)
    if base_origin:
        origins.add(base_origin)

    for step in steps_snapshot or []:
        if not isinstance(step, dict) or not step.get('enabled', True):
            continue
        url = str(step.get('url') or '').strip()
        origin = _absolute_origin(url)
        if origin:
            origins.add(origin)

    # Headers or variables alone do not identify the service being measured.
    if not base_origin and not origins:
        return None

    identity = {
        'environment_config': config,
        'step_target_origins': sorted(origins),
    }
    serialized = json.dumps(identity, sort_keys=True, separators=(',', ':'),
                            ensure_ascii=False, default=str)
    return salted_hmac('perf-testing-environment-v1', serialized,
                       algorithm='sha256').hexdigest()


def observability_metadata(load_snapshot):
    snapshot = load_snapshot if isinstance(load_snapshot, dict) else {}
    value = snapshot.get(OBSERVABILITY_KEY)
    return value if isinstance(value, dict) else {}


def persist_execution_observability(execution, env_config, steps_snapshot, sample_interval):
    """Persist only the keyed environment identity and stored-sample cadence."""
    load_snapshot = dict(execution.load_snapshot or {})
    metadata = {
        ENV_FINGERPRINT_KEY: environment_fingerprint(env_config, steps_snapshot),
        SAMPLE_INTERVAL_KEY: max(int(sample_interval), 1),
    }
    load_snapshot[OBSERVABILITY_KEY] = metadata
    execution.load_snapshot = load_snapshot
    execution.save(update_fields=['load_snapshot'])
    return metadata


def environment_comparability(execution, baseline):
    """Explain whether an execution and its baseline have provable same-target context."""
    if baseline.scenario_id != execution.scenario_id:
        return {'status': 'different', 'reason': 'scenario_mismatch'}
    baseline_execution = baseline.execution
    if baseline_execution and baseline_execution.scenario_id != execution.scenario_id:
        return {'status': 'different', 'reason': 'baseline_execution_scenario_mismatch'}
    if not baseline_execution:
        return {'status': 'unknown', 'reason': 'baseline_execution_missing'}
    if execution.status != 'COMPLETED':
        return {'status': 'unknown', 'reason': 'execution_not_completed'}
    if baseline_execution.pk == execution.pk:
        return {'status': 'unknown', 'reason': 'same_execution'}
    if baseline_execution.status != 'COMPLETED':
        return {'status': 'unknown', 'reason': 'baseline_execution_not_completed'}

    current_fingerprint = observability_metadata(execution.load_snapshot).get(
        ENV_FINGERPRINT_KEY)
    baseline_fingerprint = observability_metadata(baseline_execution.load_snapshot).get(
        ENV_FINGERPRINT_KEY)
    if not current_fingerprint or not baseline_fingerprint:
        return {'status': 'unknown', 'reason': 'environment_fingerprint_missing'}
    if current_fingerprint != baseline_fingerprint:
        return {'status': 'different', 'reason': 'environment_fingerprint_differs'}
    return {'status': 'same', 'reason': 'environment_fingerprint_matches'}


def _finite_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _timestamp_at(execution, offset):
    if not execution.start_time:
        return None
    return (execution.start_time + timedelta(seconds=int(offset))).isoformat()


def _sample_payload(sample, execution):
    payload = {'ts_offset': sample.ts_offset, 'sampled_at': _timestamp_at(execution, sample.ts_offset)}
    payload.update({field: getattr(sample, field) for field in MONITOR_FIELDS})
    return payload


def _window_payload(window, execution):
    start_at = _timestamp_at(execution, window['start_offset'])
    end_at = _timestamp_at(execution, window['end_offset'])
    first = window['_first']
    if window['sample_count'] <= MAX_WINDOW_SAMPLE_HEAD:
        monitor_samples = first
    else:
        monitor_samples = first + [
            row for index, row in window['_tail'] if index > MAX_WINDOW_SAMPLE_HEAD
        ]
    if start_at and end_at:
        copy_text = f'{start_at} / {end_at}'
    else:
        copy_text = f"offset={window['start_offset']}s..{window['end_offset']}s"
    return {
        'metric': window['metric'],
        'label': window['label'],
        'baseline_value': window['baseline_value'],
        'tolerance_pct': window['tolerance_pct'],
        'direction': window['direction'],
        'worst_value': round(window['worst_value'], 4),
        'worst_change_pct': round(window['worst_change_pct'], 2),
        'start_offset': window['start_offset'],
        'end_offset': window['end_offset'],
        'start_at': start_at,
        'end_at': end_at,
        'copy_text': copy_text,
        'sample_count': window['sample_count'],
        'sample_interval_seconds': window['sample_interval_seconds'],
        'monitor_samples': monitor_samples,
        'monitor_samples_truncated': window['sample_count'] > len(monitor_samples),
        'continuity': 'observed_samples_only',
    }


def build_regression_window_analysis(execution, baseline=None):
    """Find observed threshold-breach windows and attach their local samples."""
    if baseline is None:
        baseline = PerfBaseline.objects.filter(scenario_id=execution.scenario_id).select_related(
            'execution').first()
    if baseline is None:
        return {
            'has_baseline': False,
            'environment': {'status': 'unknown', 'reason': 'baseline_missing'},
            'evaluation_status': 'no_baseline',
            'sample_total': PerfMetricSample.objects.filter(execution=execution).count(),
            'thresholds': [],
            'unavailable_metrics': [],
            'windows': [],
        }

    environment = environment_comparability(execution, baseline)
    sample_queryset = PerfMetricSample.objects.filter(execution=execution).order_by(
        'ts_offset', 'pk')
    response = {
        'has_baseline': True,
        'baseline_execution_no': baseline.execution.execution_no if baseline.execution else '',
        'environment': environment,
        'evaluation_status': 'environment_' + environment['status'],
        'sample_total': sample_queryset.count(),
        'thresholds': [],
        'unavailable_metrics': [],
        'windows': [],
    }
    if environment['status'] != 'same':
        return response

    tolerance = {**PerfBaseline.DEFAULT_TOLERANCE, **(baseline.tolerance if isinstance(baseline.tolerance, dict) else {})}
    baseline_metrics = baseline.metrics if isinstance(baseline.metrics, dict) else {}
    definitions = []
    for metric, label, direction, tolerance_key in REGRESSION_METRICS:
        baseline_value = _finite_number(baseline_metrics.get(metric))
        tolerance_pct = _finite_number(tolerance.get(tolerance_key))
        if baseline_value is None or baseline_value <= 0 or tolerance_pct is None or tolerance_pct < 0:
            response['unavailable_metrics'].append(metric)
            continue
        definition = {
            'metric': metric,
            'label': label,
            'direction': direction,
            'baseline_value': baseline_value,
            'tolerance_pct': tolerance_pct,
        }
        definitions.append(definition)
        response['thresholds'].append(definition)

    if not definitions:
        response['evaluation_status'] = 'no_baseline_metrics'
        return response

    samples = sample_queryset
    if not response['sample_total']:
        response['evaluation_status'] = 'no_samples'
        return response

    expected_interval = observability_metadata(execution.load_snapshot).get(SAMPLE_INTERVAL_KEY)
    try:
        expected_interval = max(int(expected_interval), 1)
    except (TypeError, ValueError):
        expected_interval = None
    response['sample_interval_seconds'] = expected_interval

    active = {}
    windows = []
    total_windows = 0

    def close(metric):
        nonlocal total_windows
        window = active.pop(metric, None)
        if window:
            total_windows += 1
            if len(windows) < MAX_WINDOWS:
                windows.append(_window_payload(window, execution))

    for sample in samples.iterator(chunk_size=1000):
        offset = int(sample.ts_offset)
        for definition in definitions:
            metric = definition['metric']
            value = _finite_number(getattr(sample, metric, None))
            if value is None:
                close(metric)
                continue
            change_pct = (value - definition['baseline_value']) / definition['baseline_value'] * 100
            degraded = (change_pct > definition['tolerance_pct']
                        if definition['direction'] == 'lower_better'
                        else change_pct < -definition['tolerance_pct'])
            current = active.get(metric)
            if current and expected_interval and offset - current['end_offset'] > expected_interval * 2:
                close(metric)
                current = None
            if not degraded:
                close(metric)
                continue
            if current is None:
                current = {
                    **definition,
                    'start_offset': offset,
                    'end_offset': offset,
                    'sample_count': 0,
                    'worst_value': value,
                    'worst_change_pct': change_pct,
                    'sample_interval_seconds': expected_interval,
                    '_first': [],
                    '_tail': deque(maxlen=MAX_WINDOW_SAMPLE_TAIL),
                }
                active[metric] = current
            current['end_offset'] = offset
            current['sample_count'] += 1
            sample_payload = _sample_payload(sample, execution)
            if len(current['_first']) < MAX_WINDOW_SAMPLE_HEAD:
                current['_first'].append(sample_payload)
            current['_tail'].append((current['sample_count'], sample_payload))
            is_worse = (change_pct > current['worst_change_pct']
                        if definition['direction'] == 'lower_better'
                        else change_pct < current['worst_change_pct'])
            if is_worse:
                current['worst_value'] = value
                current['worst_change_pct'] = change_pct

    for metric in list(active):
        close(metric)

    response['window_count'] = total_windows
    response['windows_truncated'] = total_windows > len(windows)
    response['windows'] = sorted(windows, key=lambda window: (window['start_offset'], window['metric']))
    response['evaluation_status'] = 'evaluated'
    return response
