"""Read-only, evidence-backed maintenance queue projections for QI profiles."""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from typing import Iterable

from django.db.models import (
    Case,
    CharField,
    Count,
    DateTimeField,
    Exists,
    F,
    IntegerField,
    Max,
    Min,
    OuterRef,
    Q,
    Value,
    When,
    Window,
)
from django.db.models.functions import Coalesce, RowNumber
from django.utils import timezone

from apps.quality_intelligence.models import (
    QualityComparison,
    QualityEvidence,
    QualityFailure,
    QualityFailureCluster,
    QualityRun,
    QualityRunItem,
    QualityTestProfile,
)
from apps.quality_intelligence.permissions import quality_project_filter
from apps.quality_intelligence.services.flakiness import calculate_flakiness
from apps.quality_intelligence.services.redaction import bound_text, redact_text

SUPPORTED_MAINTENANCE_WINDOWS = (7, 30, 90)
MAX_PROFILE_HISTORY = 100
FAILURE_OUTCOMES = ("FAIL", "ERROR")
EXCLUDED_OUTCOMES = ("SKIP", "NOT_RUN", "INCONCLUSIVE")


def _profile_key(profile: QualityTestProfile) -> tuple[str, str, str, str, str]:
    return (
        profile.source_type,
        profile.project_type,
        profile.project_id,
        profile.test_key,
        profile.environment_fingerprint,
    )


def _row_key(row: dict) -> tuple[str, str, str, str, str]:
    return (
        row["run__source_type"],
        row["run__project_type"],
        row["run__project_id"],
        row["test_key"],
        row["profile_environment"],
    )


def _identity_filter(profiles: Iterable[QualityTestProfile], *, run_prefix: str = "run__") -> Q:
    result = Q(pk__in=[])
    for profile in profiles:
        result |= Q(
            **{
                f"{run_prefix}source_type": profile.source_type,
                f"{run_prefix}project_type": profile.project_type,
                f"{run_prefix}project_id": profile.project_id,
                "test_key": profile.test_key,
            }
        )
    return result


def _effective_environment_expression():
    return Case(
        When(environment_fingerprint__in=("", "unknown"), then=F("run__environment_fingerprint")),
        default=F("environment_fingerprint"),
        output_field=CharField(),
    )


def _event_time_expression():
    return Coalesce(
        "run__finished_at",
        "run__started_at",
        "run__created_at",
        output_field=DateTimeField(),
    )


def _visible_item_queryset(profiles, user, *, now):
    environments = {profile.environment_fingerprint for profile in profiles}
    accessible_runs = quality_project_filter(QualityRun.objects.all(), user)
    return (
        QualityRunItem.objects.filter(run__in=accessible_runs)
        .filter(_identity_filter(profiles))
        .annotate(profile_environment=_effective_environment_expression())
        .filter(profile_environment__in=environments)
        .annotate(event_at=_event_time_expression())
        .filter(event_at__gte=now - timedelta(days=90), event_at__lte=now)
    )


def maintenance_profile_queryset(user, *, days: int, params=None, now=None):
    """Select only profiles with a source-backed maintenance signal."""
    now = now or timezone.now()
    cutoff = now - timedelta(days=days)
    open_cluster = QualityFailureCluster.objects.filter(
        source_type=OuterRef("source_type"),
        project_type=OuterRef("project_type"),
        project_id=OuterRef("project_id"),
        test_key=OuterRef("test_key"),
        environment_fingerprint=OuterRef("environment_fingerprint"),
        resolved_at__isnull=True,
    )
    regression = QualityComparison.objects.filter(
        profile_id=OuterRef("pk"), verdict="REGRESSED", run__in=quality_project_filter(QualityRun.objects.all(), user),
    ).filter(
        Q(metric_key__icontains="duration")
        | Q(metric_key__icontains="time")
        | Q(metric_key__icontains="latency")
    ).filter(Q(run__finished_at__gte=cutoff) | Q(run__finished_at__isnull=True, run__created_at__gte=cutoff))
    assertion_gap = QualityRunItem.objects.filter(
        run__source_type=OuterRef("source_type"),
        run__project_type=OuterRef("project_type"),
        run__project_id=OuterRef("project_id"),
        run__created_at__gte=cutoff,
        test_key=OuterRef("test_key"),
        details__assertions_present=False,
    ).annotate(profile_environment=_effective_environment_expression()).filter(
        profile_environment=OuterRef("environment_fingerprint")
    )
    queryset = QualityTestProfile.objects.all()
    if params is not None:
        from apps.quality_intelligence.filters import apply_quality_filters

        queryset = apply_quality_filters(queryset, params, date_field="last_seen_at")
    queryset = quality_project_filter(queryset, user).annotate(
        has_open_cluster=Exists(open_cluster),
        has_regression=Exists(regression),
        has_assertion_gap=Exists(assertion_gap),
    ).filter(
        Q(last_seen_at__lt=cutoff)
        | Q(reliability_status="FLAKY")
        | Q(fail_count__gt=0)
        | Q(has_open_cluster=True)
        | Q(has_regression=True)
        | Q(has_assertion_gap=True)
    )
    priority = Case(
        When(has_open_cluster=True, then=Value(0)),
        When(has_regression=True, then=Value(1)),
        When(reliability_status="FLAKY", then=Value(2)),
        When(fail_count__gte=3, then=Value(3)),
        When(last_seen_at__lt=cutoff, then=Value(4)),
        default=Value(5),
        output_field=IntegerField(),
    )
    return queryset.annotate(queue_order=priority).order_by("queue_order", "-last_seen_at", "pk")


def _period_stats(items, cutoffs):
    expressions = {}
    for days, cutoff in cutoffs.items():
        in_period = Q(event_at__gte=cutoff)
        expressions[f"attempts_{days}"] = Count("id", filter=in_period)
        expressions[f"passes_{days}"] = Count("id", filter=in_period & Q(outcome="PASS"))
        expressions[f"failures_{days}"] = Count("id", filter=in_period & Q(outcome__in=FAILURE_OUTCOMES))
        expressions[f"excluded_{days}"] = Count("id", filter=in_period & Q(outcome__in=EXCLUDED_OUTCOMES))
    expressions["first_failure_at"] = Min("event_at", filter=Q(outcome__in=FAILURE_OUTCOMES))
    expressions["last_failure_at"] = Max("event_at", filter=Q(outcome__in=FAILURE_OUTCOMES))
    expressions["last_success_at"] = Max("event_at", filter=Q(outcome="PASS"))
    return {
        _row_key(row): row
        for row in items.values(
            "run__source_type", "run__project_type", "run__project_id", "test_key", "profile_environment"
        ).annotate(**expressions)
    }


def _latest_items(items, profiles):
    max_window = min(max((profile.window_size for profile in profiles), default=20), MAX_PROFILE_HISTORY)
    identity_fields = [
        F("run__source_type"), F("run__project_type"), F("run__project_id"),
        F("test_key"), F("profile_environment"),
    ]
    return list(
        items.annotate(
            recent_rank=Window(
                expression=RowNumber(),
                partition_by=identity_fields,
                order_by=[F("event_at").desc(), F("created_at").desc(), F("attempt").desc(), F("id").desc()],
            )
        ).filter(recent_rank__lte=max_window).order_by(
            "run__source_type", "run__project_type", "run__project_id", "test_key", "profile_environment", "recent_rank"
        ).values(
            "id", "run_id", "run__source_type", "run__project_type", "run__project_id",
            "test_key", "profile_environment", "outcome", "attempt", "created_at", "event_at",
        )
    )


def _retry_stats(items):
    later_pass = QualityRunItem.objects.filter(
        run_id=OuterRef("run_id"),
        test_key=OuterRef("test_key"),
        outcome="PASS",
        attempt__gt=OuterRef("attempt"),
    ).annotate(profile_environment=_effective_environment_expression()).filter(
        profile_environment=OuterRef("profile_environment")
    )
    grouped = items.filter(outcome__in=FAILURE_OUTCOMES).annotate(
        recovered=Exists(later_pass)
    ).values(
        "run__source_type", "run__project_type", "run__project_id", "test_key", "profile_environment"
    ).annotate(
        failed_runs=Count("run_id", distinct=True),
        recovered_runs=Count("run_id", distinct=True, filter=Q(recovered=True)),
    )
    return {_row_key(row): row for row in grouped}


def _clusters_for_profiles(profiles, user):
    identity_filter = Q(pk__in=[])
    for profile in profiles:
        identity_filter |= Q(
            source_type=profile.source_type,
            project_type=profile.project_type,
            project_id=profile.project_id,
            test_key=profile.test_key,
            environment_fingerprint=profile.environment_fingerprint,
        )
    cluster_rank = Case(
        When(resolved_at__isnull=True, then=Value(0)),
        default=Value(1),
        output_field=IntegerField(),
    )
    clusters = quality_project_filter(QualityFailureCluster.objects.all(), user).filter(
        identity_filter
    ).select_related("owner", "defect").annotate(
        cluster_rank=Window(
            expression=RowNumber(),
            partition_by=[F("source_type"), F("project_type"), F("project_id"), F("test_key"), F("environment_fingerprint")],
            order_by=[cluster_rank.asc(), F("last_seen_at").desc(nulls_last=True), F("pk").desc()],
        )
    ).filter(cluster_rank=1)
    return {
        (row.source_type, row.project_type, row.project_id, row.test_key, row.environment_fingerprint): row
        for row in clusters
    }


def _duplicate_signatures(profiles, clusters, user):
    signature_keys = {
        (cluster.source_type, cluster.project_type, cluster.project_id, cluster.environment_fingerprint, cluster.signature)
        for cluster in clusters.values()
        if cluster.resolved_at is None
    }
    if not signature_keys:
        return set()
    signatures = {key[-1] for key in signature_keys}
    rows = quality_project_filter(QualityFailureCluster.objects.all(), user).filter(
        resolved_at__isnull=True, signature__in=signatures
    ).values("source_type", "project_type", "project_id", "environment_fingerprint", "signature").annotate(
        distinct_tests=Count("test_key", distinct=True)
    ).filter(distinct_tests__gt=1)
    duplicate_keys = {
        (row["source_type"], row["project_type"], row["project_id"], row["environment_fingerprint"], row["signature"])
        for row in rows
    }
    return signature_keys & duplicate_keys


def _evidence_summary(item_ids):
    counts = defaultdict(lambda: {"count": 0, "available": 0, "unavailable": 0, "redacted": 0, "types": []})
    if not item_ids:
        return counts
    for row in QualityEvidence.objects.filter(item_id__in=item_ids, run_id=F('item__run_id')).values(
        "item_id", "availability", "evidence_type"
    ).annotate(record_count=Count("pk")):
        item = counts[row["item_id"]]
        item["count"] += row["record_count"]
        item[row["availability"].lower()] += row["record_count"]
        if row["evidence_type"] not in item["types"]:
            item["types"].append(row["evidence_type"])
    return counts


def _failure_summary(failure):
    if failure is None:
        return None
    return {
        "id": failure.pk,
        "taxonomy_code": failure.taxonomy_code,
        "subtype": failure.subtype,
        "classifier": failure.classifier,
        "reviewed_at": failure.reviewed_at,
        "reviewer_id": failure.reviewer_id,
        "review_note": bound_text(redact_text(failure.review_note, max_length=1024), 1024),
        "rule_id": failure.rule_id,
    }


def build_maintenance_queue_rows(profiles, user, *, days: int, now=None):
    """Build bounded, read-only queue rows from the requested profile page."""
    if days not in SUPPORTED_MAINTENANCE_WINDOWS:
        raise ValueError("days must be one of 7, 30, or 90")
    profiles = list(profiles)
    if not profiles:
        return []
    now = now or timezone.now()
    cutoffs = {window: now - timedelta(days=window) for window in SUPPORTED_MAINTENANCE_WINDOWS}
    items = _visible_item_queryset(profiles, user, now=now)
    selected_items = items.filter(event_at__gte=cutoffs[days])
    stats = _period_stats(items, cutoffs)
    selected_stats = _period_stats(selected_items, {days: cutoffs[days]}) if days != 90 else stats
    recent_rows = _latest_items(items, profiles)
    recent_by_profile = defaultdict(list)
    for row in recent_rows:
        recent_by_profile[_row_key(row)].append(row)
    latest_failure_by_profile = {
        key: next((row for row in rows if row['event_at'] >= cutoffs[days] and row["outcome"] in FAILURE_OUTCOMES), None)
        for key, rows in recent_by_profile.items()
    }

    retry_stats = _retry_stats(selected_items.exclude(run__source_type='CI'))
    clusters = _clusters_for_profiles(profiles, user)
    from apps.executions.serializers import accessible_execution_projects
    linked_projects = {cluster.mapped_project_id for cluster in clusters.values() if cluster.mapped_project_id}
    linked_projects.update(cluster.defect.project_id for cluster in clusters.values() if cluster.defect_id)
    visible_links = set(accessible_execution_projects(user).filter(pk__in=linked_projects).values_list('pk', flat=True))
    duplicate_keys = _duplicate_signatures(profiles, clusters, user)

    failed_item_ids = {
        row["id"] for row in latest_failure_by_profile.values() if row is not None
    }
    failures_by_item = {}
    failure_rows = QualityFailure.objects.filter(
        item_id__in=failed_item_ids, run_id=F('item__run_id'),
        run__in=quality_project_filter(QualityRun.objects.all(), user),
    ).select_related("item").order_by("-created_at", "-pk")
    for failure in failure_rows:
        failures_by_item.setdefault(failure.item_id, failure)

    latest_items = {}
    for key, rows in recent_by_profile.items():
        latest_items[key] = next((row for row in rows if row["event_at"] >= cutoffs[days]), None)
    details_by_item = {
        item.pk: item.details
        for item in QualityRunItem.objects.filter(
            pk__in=[row["id"] for row in latest_items.values() if row is not None]
        ).only("pk", "details")
    }
    evidence_by_item = _evidence_summary(failed_item_ids)

    result = []
    for profile in profiles:
        key = _profile_key(profile)
        period_row = stats.get(key, {})
        retry_row = retry_stats.get(key, {})
        rows = recent_by_profile.get(key, [])
        profile_cluster = clusters.get(key)
        if profile_cluster and profile_cluster.mapped_project_id and profile_cluster.mapped_project_id not in visible_links:
            profile_cluster = None
        defect = profile_cluster.defect if profile_cluster and profile_cluster.defect_id else None
        if defect and defect.project_id not in visible_links:
            defect = None
        newest_failure_row = latest_failure_by_profile.get(key)
        failure = failures_by_item.get(newest_failure_row["id"]) if newest_failure_row else None
        evidence = evidence_by_item.get(newest_failure_row["id"], {}) if newest_failure_row else {}

        assertion_status = "UNKNOWN"
        latest_item = latest_items.get(key)
        details = details_by_item.get(latest_item["id"], {}) if latest_item else {}
        if profile.source_type == "API" and isinstance(details, dict):
            if details.get("assertions_present") is True:
                assertion_status = "RECORDED"
            elif details.get("assertions_present") is False:
                assertion_status = "NONE_RECORDED"

        stability = {}
        for window in SUPPORTED_MAINTENANCE_WINDOWS:
            window_items = [row for row in rows if row["event_at"] >= cutoffs[window]]
            effective_window = min(max(1, profile.window_size), MAX_PROFILE_HISTORY)
            analysis = calculate_flakiness(
                [
                    {
                        "outcome": row["outcome"],
                        "observed_at": row["event_at"],
                        "test_key": profile.test_key,
                        "environment_fingerprint": profile.environment_fingerprint,
                        "source_type": profile.source_type,
                        "project_type": profile.project_type,
                        "project_id": profile.project_id,
                    }
                    for row in reversed(window_items)
                ],
                window_size=effective_window,
                min_attempts=max(1, profile.min_attempts),
                test_key=profile.test_key,
                environment_fingerprint=profile.environment_fingerprint,
                source_type=profile.source_type,
                project_type=profile.project_type,
                project_id=profile.project_id,
            )
            attempts = int(period_row.get(f"attempts_{window}") or 0)
            passes = int(period_row.get(f"passes_{window}") or 0)
            failed = int(period_row.get(f"failures_{window}") or 0)
            excluded = int(period_row.get(f"excluded_{window}") or 0)
            eligible = passes + failed
            stability[str(window)] = {
                "attempts": attempts,
                "passes": passes,
                "failures": failed,
                "excluded": excluded,
                "eligible": eligible,
                "failure_rate": round(failed / eligible, 4) if eligible else None,
                "status": analysis["status"],
                "sample_count": analysis["sample_count"],
                "transition_count": analysis["transition_count"],
                "sample_limited": profile.window_size > MAX_PROFILE_HISTORY,
            }

        # Collapse retries to the latest attempt for each run, then count only
        # adjacent failed runs. Inconclusive/skip rows do not claim a failure.
        final_outcome_per_run = []
        seen_runs = set()
        for row in rows:
            if row['event_at'] < cutoffs[days] or row["run_id"] in seen_runs:
                continue
            seen_runs.add(row["run_id"])
            final_outcome_per_run.append(row["outcome"])
        consecutive_failures = 0
        for outcome in final_outcome_per_run:
            if outcome in FAILURE_OUTCOMES:
                consecutive_failures += 1
            elif outcome == "PASS":
                break

        signals = []
        if profile.last_seen_at and profile.last_seen_at < cutoffs[days]:
            signals.append("LONG_UNEXECUTED")
        if stability[str(days)]["status"] == "FLAKY":
            signals.append("FLAKY")
        if consecutive_failures >= 3:
            signals.append("CONTINUOUS_FAILURE")
        if failure and (failure.rule_id.endswith(".LOCATOR") or failure.subtype.lower() == "locator"):
            signals.append("LOCATOR_FAILURE")
        if failure and failure.taxonomy_code == "UNKNOWN" and failure.classifier != "HUMAN":
            signals.append("UNCLASSIFIED_FAILURE")
        if newest_failure_row and (failure is None or failure.reviewed_at is None):
            signals.append("PENDING_REVIEW")
        if failure and profile_cluster and profile_cluster.resolved_at is None and failure.taxonomy_code in {"PRODUCT", "PERFORMANCE"}:
            signals.append("DEFECT_FOLLOW_UP")
        regression = bool(getattr(profile, "has_regression", False))
        if regression:
            signals.append("DURATION_REGRESSION")
        if assertion_status == "NONE_RECORDED":
            signals.append("NO_EFFECTIVE_ASSERTIONS")
        if profile_cluster and profile_cluster.resolved_at is None and profile_cluster.signature:
            duplicate_key = (
                profile_cluster.source_type, profile_cluster.project_type, profile_cluster.project_id,
                profile_cluster.environment_fingerprint, profile_cluster.signature,
            )
            if duplicate_key in duplicate_keys:
                signals.append("POTENTIAL_DUPLICATE_SCENARIO")
        if period_row.get("failures_90") or profile.fail_count:
            signals.append("FAILURE_HISTORY")

        evidence_state = "MISSING"
        if evidence.get("available", 0):
            evidence_state = "AVAILABLE"
        elif evidence.get("redacted", 0):
            evidence_state = "REDACTED"
        elif evidence.get("unavailable", 0):
            evidence_state = "UNAVAILABLE"
        retry_failed_runs = int(retry_row.get("failed_runs") or 0)
        retry_recovered_runs = int(retry_row.get("recovered_runs") or 0)
        result.append({
            "profile": {
                "id": profile.pk,
                "source_type": profile.source_type,
                "project_type": profile.project_type,
                "project_id": profile.project_id,
                "test_key": profile.test_key,
                "name": profile.name,
                "environment_fingerprint": profile.environment_fingerprint,
            },
            "window_days": days,
            "signals": list(dict.fromkeys(signals)),
            "stability": stability,
            "consecutive_failure_runs": consecutive_failures,
            "first_failure_at": selected_stats.get(key, {}).get("first_failure_at"),
            "last_failure_at": selected_stats.get(key, {}).get("last_failure_at"),
            "last_success_at": selected_stats.get(key, {}).get("last_success_at"),
            # CI case occurrences are not proof of retries (e.g. parameterized tests).
            "retry_failed_runs": retry_failed_runs if profile.source_type != 'CI' else None,
            "retry_recovered_runs": retry_recovered_runs if profile.source_type != 'CI' else None,
            "review": _failure_summary(failure),
            "pending_review": bool(newest_failure_row and (failure is None or failure.reviewed_at is None)),
            "cluster_id": profile_cluster.pk if profile_cluster else None,
            "assigned_owner_id": profile_cluster.owner_id if profile_cluster else None,
            "assigned_owner_name": profile_cluster.owner.username if profile_cluster and profile_cluster.owner else "",
            "defect_id": defect.pk if defect else None,
            "defect_title": defect.title if defect else "",
            "assignment_status": "ASSIGNED" if profile_cluster and profile_cluster.owner_id else ("UNASSIGNED" if profile_cluster and profile_cluster.resolved_at is None else "NONE"),
            "evidence": {
                "state": evidence_state,
                "count": evidence.get("count", 0),
                "types": evidence.get("types", []),
                "failure_item_id": newest_failure_row["id"] if newest_failure_row else None,
            },
            "assertion_status": assertion_status,
            "impact_scope": "UNKNOWN",
            "version_scope": "UNKNOWN",
            "classification_mode": "deterministic",
            "automated_action": False,
        })
    return result


__all__ = [
    "MAX_PROFILE_HISTORY",
    "SUPPORTED_MAINTENANCE_WINDOWS",
    "build_maintenance_queue_rows",
    "maintenance_profile_queryset",
]
