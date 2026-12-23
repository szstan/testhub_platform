"""Read-only release triage. Does not run a gate, override one, or approve a release."""
from collections import Counter, defaultdict
import re

from django.db.models import Exists, OuterRef, Q, Subquery
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.defects.models import Defect
from .models import ExecutionArtifact, ExecutionJob, ExecutionJobVariant, ExecutionQualityGateEvaluation
from .run_comparison import SUCCESS_STATUSES, TERMINAL_STATUSES, _trusted_final_evidence

MAX_JOBS = 250
_GITHUB_RUN = re.compile(
    r'github:([\w.-]+/[\w.-]+):run:([1-9]\d*):attempt:([1-9]\d*):suite:([\w-]+):shard:(\d+)'
)


def _identity(job):
    # Only group explicit retries. Equal case names or commit hashes are not retry proof.
    if job.source_type == 'ci':
        match = _GITHUB_RUN.fullmatch(job.source_id or '')
        if match:
            repo, run, attempt, suite, shard = match.groups()
            return (job.build_id, repo, run, suite, shard), int(attempt)
    return (job.pk,), 1


def _evidence(job, gate):
    attempt = job.final_attempt
    if job.final_status not in TERMINAL_STATUSES or job.status != job.final_status:
        return 'incomplete'
    if job.final_status not in SUCCESS_STATUSES:
        return 'failed'
    if not attempt or attempt.job_id != job.pk or not attempt.is_final:
        return 'missing_result'
    summary = job.final_result
    if not isinstance(summary, dict) or not summary:
        return 'missing_result'
    if job.has_variants or job.dataset_id or job.dataset_snapshot:
        if _trusted_final_evidence(job, require_success=True)[2]:
            return 'missing_result'
    elif attempt.status != job.final_status:
        return 'missing_result'
    if gate and gate.attempt_id == attempt.pk and not gate.passed:
        return 'gate_failed'
    if job.source_type == 'ci':
        counts = [summary.get(k) for k in ('total', 'passed', 'failed', 'skipped', 'matched', 'unmatched')]
        if not all(type(n) is int and n >= 0 for n in counts):
            return 'missing_result'
        total, passed, failed, skipped, matched, unmatched = counts
        if not total or passed + failed + skipped != total or matched + unmatched != total:
            return 'missing_result'
        if failed:
            return 'failed'
        if skipped or unmatched:
            return 'incomplete'
        if not job.has_report:
            return 'missing_report'
    if not gate or gate.attempt_id != attempt.pk:
        return 'missing_gate'
    # Never use a previous attempt's green check or an outdated policy receipt.
    snapshot = job.quality_gate_result
    if (not isinstance(snapshot, dict) or snapshot.get('passed') is not True
            or gate.summary != snapshot.get('summary') or gate.policy_version != snapshot.get('policy_version')
            or gate.policy_snapshot != snapshot.get('policy_snapshot') or gate.failures):
        return 'missing_gate'
    from .result_events import redact_result_payload
    from .gate_policy import finite_json_value
    if gate.summary != redact_result_payload(finite_json_value(summary)):
        return 'missing_gate'
    return 'checked'


def build_decision(build, scope):
    if scope not in ('build', 'version'):
        raise ValidationError({'scope': 'scope must be build or version'})
    version_id = build.version_id
    if version_id and not build.version.projects.filter(pk=build.project_id).exists():
        raise ValidationError({'version': 'Build version does not belong to the project'})
    if scope == 'version' and not version_id:
        raise ValidationError({'version': 'Select a build with a version'})
    base = ExecutionJob.objects.filter(project_id=build.project_id)
    if scope == 'version':
        base = base.filter(Q(version_id=version_id) | Q(build__version_id=version_id, build__project_id=build.project_id))
    else:
        base = base.filter(build=build)
    latest_gate = ExecutionQualityGateEvaluation.objects.filter(job_id=OuterRef('pk'), stage='release').order_by('-created_at', '-pk')
    report = ExecutionArtifact.objects.filter(
        attempt_id=OuterRef('final_attempt_id'), content_hash=OuterRef('final_result__source_sha256'),
    ).filter(Q(retention_until__isnull=True) | Q(retention_until__gt=timezone.now()))
    jobs = list(base.select_related('final_attempt', 'build').annotate(
        gate_id=Subquery(latest_gate.values('pk')[:1]),
        has_report=Exists(report), has_variants=Exists(ExecutionJobVariant.objects.filter(job_id=OuterRef('pk'))),
    ).order_by('-created_at', '-pk')[:MAX_JOBS + 1])
    if len(jobs) > MAX_JOBS:
        raise ValidationError({'scope': f'More than {MAX_JOBS} jobs; narrow the scope. No partial verdict.'})
    gates = ExecutionQualityGateEvaluation.objects.in_bulk([j.gate_id for j in jobs if j.gate_id])
    groups = defaultdict(list)
    for job in jobs:
        series, number = _identity(job)
        groups[series].append((number, job))
    rows, totals = [], Counter()
    for items in groups.values():
        items.sort(key=lambda pair: (pair[0], pair[1].pk))
        number, job = items[-1]
        first = items[0][1]
        gate = gates.get(job.gate_id)
        reason = _evidence(job, gate)
        if any((j.build_id and j.build.project_id != build.project_id)
               or (version_id and j.version_id and j.version_id != version_id)
               or (j.build_id and j.build.version_id and j.build.version_id != version_id) for _, j in items):
            reason = 'scope_conflict'
        elif len({n for n, _ in items}) != len(items):
            reason = 'scope_conflict'
        elif number != len(items) and reason not in {'failed', 'gate_failed'}:
            reason = 'incomplete'
        recovered = (number == len(items) and reason not in {'scope_conflict', 'incomplete', 'missing_result'}
                     and first.status in ('failed', 'blocked') and job.status in SUCCESS_STATUSES)
        totals[reason] += 1
        totals['recovered'] += int(recovered)
        rows.append({
            'job': job.pk, 'first_job': first.pk, 'build': job.build_id if job.build_id and job.build.project_id == build.project_id else None,
            'source': job.source_type, 'attempts': len(items), 'first_status': first.status,
            'status': job.status, 'reason': reason, 'recovered': recovered,
            'evaluation': job.gate_id, 'policy': gate.policy_version if gate else '',
        })
    defects = Defect.objects.filter(project_id=build.project_id, severity__in=['blocker', 'critical']).exclude(
        status__in=['verified', 'rejected', 'closed'],
    )
    if version_id:
        defects = defects.filter(Q(version_id=version_id) | Q(version_id=None))
    severe = defects.count()
    blocked = severe or totals['failed'] or totals['gate_failed'] or totals['scope_conflict']
    verdict = 'blocked' if blocked else 'incomplete' if not rows or totals['checked'] != len(rows) else 'review'
    return {
        'scope': scope, 'project': build.project_id, 'build': build.pk, 'version': version_id,
        'verdict': verdict, 'jobs': len(jobs), 'series': len(rows), 'recovered': totals['recovered'],
        'checked': totals['checked'], 'open_severe_defects': severe, 'rows': rows,
    }
