# -*- coding: utf-8 -*-
"""
多执行对照快照服务：
- build_snapshot：构建指标矩阵快照（与原 GET compare 响应结构一致），供 API 与持久化报告共用
- trim_snapshot_for_ai：压缩快照为文本矩阵喂给 LLM
"""

import json
from itertools import islice

from rest_framework.exceptions import ValidationError

MAX_COMPARISON_EXECUTIONS = 5
MAX_COMPARISON_STAT_ROWS = 2000
MAX_COMPARISON_MATRIX_CELLS = 5000
MAX_COMPARISON_LOAD_CHARS = 512 * 1024
MAX_COMPARISON_SNAPSHOT_BYTES = 2 * 1024 * 1024


def parse_comparison_ids(raw_ids):
    """Bound raw admission work before coercing IDs or accessing the database."""
    if not isinstance(raw_ids, (list, tuple)):
        raise ValidationError({'error': '执行 ID 必须为数组'})
    if len(raw_ids) > MAX_COMPARISON_EXECUTIONS:
        raise ValidationError({'error': '一次最多对比 5 次执行'})
    ids = []
    for value in raw_ids:
        text = str(value).strip()
        if (isinstance(value, bool) or not text.isascii() or not text.isdecimal()
                or len(text) > 19 or not 0 < int(text) <= 9223372036854775807):
            raise ValidationError({'error': '执行 ID 必须为有效正整数'})
        execution_id = int(text)
        if execution_id not in ids:
            ids.append(execution_id)
    if len(ids) < 2:
        raise ValidationError({'error': '至少选择 2 次执行进行对比'})
    return ids


METRIC_KEYS = ['total_requests', 'tps', 'peak_tps', 'avg_rt', 'p90_rt',
               'p95_rt', 'p99_rt', 'max_rt', 'error_rate']


def _compute_deltas(base_summary, summary):
    deltas = {}
    for key in METRIC_KEYS:
        base_val = base_summary.get(key)
        cur_val = summary.get(key)
        if isinstance(base_val, (int, float)) and base_val and \
                isinstance(cur_val, (int, float)):
            deltas[key] = round((cur_val - base_val) / base_val * 100, 2)
        else:
            deltas[key] = None
    return deltas


def build_snapshot(executions, reference_execution_id=None):
    """Build a comparison snapshot with bounded, batched sample/stat queries."""
    from collections import defaultdict
    from django.db.models import Count, QuerySet, Sum, TextField
    from django.db.models.functions import Cast, Length

    from ..models import PerfExecution, PerfMetricSample, PerfRequestStat
    from ..serializers import PerfMetricSampleSerializer
    from .metrics import query_downsampled_points_by_partition

    executions = (list(executions[:MAX_COMPARISON_EXECUTIONS + 1])
                  if isinstance(executions, QuerySet)
                  else list(islice(executions, MAX_COMPARISON_EXECUTIONS + 1)))
    if len(executions) > MAX_COMPARISON_EXECUTIONS:
        raise ValidationError({'error': '一次最多对比 5 次执行'})
    if not executions:
        return {
            'baseline_execution_no': '',
            'reference_execution_id': None,
            'metric_keys': METRIC_KEYS,
            'executions': [],
            'step_comparison': [],
        }

    reference = executions[0]
    if reference_execution_id:
        for execution in executions:
            if execution.id == reference_execution_id:
                reference = execution
                break

    execution_ids = [execution.id for execution in executions]
    load_chars = PerfExecution.objects.filter(pk__in=execution_ids).aggregate(
        total=Sum(Length(Cast('load_snapshot', TextField()))))['total'] or 0
    if load_chars > MAX_COMPARISON_LOAD_CHARS:
        raise ValidationError({'error': '所选执行的负载快照过大，请减少对比范围'})
    # The HTTP callers defer this JSON field until its combined size is checked.
    load_snapshots = dict(PerfExecution.objects.filter(pk__in=execution_ids)
                          .values_list('pk', 'load_snapshot'))
    load_snapshots = {
        execution_id: {
            key: value for key, value in snapshot.items()
            if key != '_perf_observability'
        } if isinstance(snapshot, dict) else snapshot
        for execution_id, snapshot in load_snapshots.items()
    }

    stats = list(PerfRequestStat.objects.filter(execution_id__in=execution_ids)
                 .only('execution', 'step_name', 'tps', 'avg_rt', 'p95_rt', 'error_rate')
                 .order_by('pk')[:MAX_COMPARISON_STAT_ROWS + 1])
    if len(stats) > MAX_COMPARISON_STAT_ROWS:
        raise ValidationError({'error': '所选执行的步骤统计超过 2000 行，请减少对比范围'})
    stats_by_execution = defaultdict(list)
    stats_by_key = {}
    step_names = []
    seen_names = set()
    for stat in stats:
        stats_by_execution[stat.execution_id].append(stat)
        stats_by_key.setdefault((stat.execution_id, stat.step_name), stat)
    for execution in executions:
        for stat in stats_by_execution[execution.id]:
            if stat.step_name not in seen_names:
                seen_names.add(stat.step_name)
                step_names.append(stat.step_name)
    if len(step_names) * len(executions) > MAX_COMPARISON_MATRIX_CELLS:
        raise ValidationError({'error': '对比矩阵超过 5000 个单元格，请减少对比范围'})

    sample_queryset = PerfMetricSample.objects.filter(
        execution_id__in=execution_ids).order_by()
    sample_totals = dict(sample_queryset.values('execution_id').annotate(
        total=Count('pk')).values_list('execution_id', 'total'))
    sampled_rows = query_downsampled_points_by_partition(
        sample_queryset, sample_totals, 300, 'execution_id')
    samples_by_execution = defaultdict(list)
    for sample in sampled_rows:
        samples_by_execution[sample.execution_id].append(sample)

    base_summary = reference.summary or {}
    items = []
    for execution in executions:
        summary = execution.summary or {}
        samples = PerfMetricSampleSerializer(
            samples_by_execution[execution.id], many=True).data
        items.append({
            'id': execution.id,
            'execution_no': execution.execution_no,
            'scenario_name': execution.scenario.name if execution.scenario else '',
            'status': execution.status,
            'sla_result': execution.sla_result,
            'created_at': execution.created_at.isoformat() if execution.created_at else None,
            'duration': execution.duration,
            'load_snapshot': load_snapshots.get(execution.id, {}),
            'is_reference': execution.id == reference.id,
            'summary': {key: summary.get(key) for key in METRIC_KEYS},
            'delta_pct': _compute_deltas(base_summary, summary),
            'samples': samples,
        })

    step_rows = []
    for name in step_names:
        values = []
        for execution in executions:
            stat = stats_by_key.get((execution.id, name))
            if stat:
                values.append({
                    'execution_no': execution.execution_no,
                    'tps': stat.tps,
                    'avg_rt': stat.avg_rt,
                    'p95_rt': stat.p95_rt,
                    'error_rate': stat.error_rate,
                })
            else:
                values.append({'execution_no': execution.execution_no})
        step_rows.append({'step_name': name, 'values': values})

    snapshot = {
        'baseline_execution_no': reference.execution_no,
        'reference_execution_id': reference.id,
        'metric_keys': METRIC_KEYS,
        'executions': items,
        'step_comparison': step_rows,
    }
    if len(json.dumps(snapshot, ensure_ascii=False).encode('utf-8')) > MAX_COMPARISON_SNAPSHOT_BYTES:
        raise ValidationError({'error': '对比快照超过 2 MiB，请减少对比范围'})
    return snapshot


def trim_snapshot_for_ai(snapshot, max_chars=2000):
    """压缩快照为文本矩阵：每执行一行核心指标 + 相对基准 Δ%。"""
    fmt = lambda v: f'{v:.2f}' if isinstance(v, (int, float)) else '-'
    lines = [f"基准执行: {snapshot.get('baseline_execution_no')}",
             '执行 | TPS | 峰值TPS | 平均RT | P95 | P99 | 错误率% | ΔTPS% | ΔP95% | Δ错误率']
    for item in snapshot.get('executions', []):
        s = item.get('summary') or {}
        d = item.get('delta_pct') or {}
        lines.append(' | '.join([
            str(item.get('execution_no', '')),
            fmt(s.get('tps')), fmt(s.get('peak_tps')), fmt(s.get('avg_rt')),
            fmt(s.get('p95_rt')), fmt(s.get('p99_rt')), fmt(s.get('error_rate')),
            fmt(d.get('tps')), fmt(d.get('p95_rt')), fmt(d.get('error_rate')),
        ]))

    step_rows = snapshot.get('step_comparison') or []
    if step_rows:
        lines.append('')
        lines.append('接口级对比（步骤 | 各执行 TPS/P95/错误率%）:')
        for row in step_rows[:20]:
            vals = ['{}/{}/{}'.format(
                fmt(v.get('tps')), fmt(v.get('p95_rt')), fmt(v.get('error_rate')))
                for v in row.get('values', [])]
            lines.append(f"{row.get('step_name')}: " + '; '.join(vals))

    text = '\n'.join(lines)
    return text[:max_chars]
