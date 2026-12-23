from datetime import timedelta

import pytest
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from apps.projects.models import Project
from apps.quality_intelligence.models import (
    QualityEvidence,
    QualityFailure,
    QualityFailureReviewAudit,
    QualityRun,
    QualityRunItem,
    QualityTestProfile,
)
from apps.quality_intelligence.services.clusters import sync_failure_clusters
from apps.users.models import User

pytestmark = pytest.mark.django_db


def _client(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def _profile(project, key, *, last_seen=None, fail_count=0, source="API", environment="staging"):
    return QualityTestProfile.objects.create(
        source_type=source,
        project_type="PROJECT",
        project_id=str(project.pk),
        test_key=key,
        name=key,
        environment_fingerprint=environment,
        fail_count=fail_count,
        last_seen_at=last_seen,
    )


def _run(project, key, *, days_ago, outcomes, source="API", environment="staging"):
    finished = timezone.now() - timedelta(days=days_ago)
    run = QualityRun.objects.create(
        source_type=source,
        source_scope="CASE",
        source_execution_id=f"maintenance-{source}-{key}-{days_ago}",
        project_type="PROJECT",
        project_id=str(project.pk),
        environment_fingerprint=environment,
        finished_at=finished,
    )
    items = []
    failures = []
    for attempt, outcome in enumerate(outcomes, start=1):
        item = QualityRunItem.objects.create(
            run=run,
            source_item_type="CASE",
            test_key=key,
            name=key,
            outcome=outcome,
            attempt=attempt,
            environment_fingerprint=environment,
            details={"assertions_present": False} if source == "API" else {},
        )
        items.append(item)
        if outcome in {"FAIL", "ERROR"}:
            failures.append(QualityFailure.objects.create(
                run=run,
                item=item,
                dedupe_key=f"maintenance-failure-{item.pk}",
                taxonomy_code="PRODUCT",
                initial_taxonomy_code="PRODUCT",
                signature=f"failure-{key}",
                message="assertion failed",
            ))
    return run, items, failures


def test_queue_reports_rolling_windows_retry_recovery_review_evidence_and_assignment():
    owner = User.objects.create_user(username="maintenance-owner", password="pw")
    project = Project.objects.create(name="Maintenance project", owner=owner)
    now = timezone.now()
    profile = _profile(project, "checkout.payment", last_seen=now, fail_count=2)
    retry_run, retry_items, retry_failures = _run(
        project, profile.test_key, days_ago=1, outcomes=["FAIL", "PASS"]
    )
    _run(project, profile.test_key, days_ago=12, outcomes=["FAIL"])
    _run(project, profile.test_key, days_ago=45, outcomes=["PASS"])
    clusters = sync_failure_clusters(retry_run)
    cluster = clusters[0]
    cluster.owner = owner
    cluster.save(update_fields=["owner", "updated_at"])

    # The most recent failed attempt was corrected by a human, with evidence retained.
    retry_failure = retry_failures[0]
    retry_failure.taxonomy_code = "TEST"
    retry_failure.subtype = "assertion_error"
    retry_failure.classifier = "HUMAN"
    retry_failure.reviewer = owner
    retry_failure.reviewed_at = now
    retry_failure.review_note = "Confirmed assertion mapping"
    retry_failure.save(update_fields=[
        "taxonomy_code", "subtype", "classifier", "reviewer", "reviewed_at", "review_note", "updated_at"
    ])
    QualityFailureReviewAudit.objects.create(
        failure=retry_failure,
        source_failure_key=retry_failure.dedupe_key,
        actor=owner,
        previous_taxonomy="PRODUCT",
        new_taxonomy="TEST",
        note="Confirmed assertion mapping",
    )
    QualityEvidence.objects.create(
        run=retry_run,
        item=retry_items[0],
        evidence_type="ASSERTION",
        snippet="expected and actual values differ",
        availability="AVAILABLE",
    )

    response = _client(owner).get("/api/quality-intelligence/maintenance/?days=30")
    assert response.status_code == 200, response.data
    row = next(result for result in response.data["results"] if result["profile"]["id"] == profile.pk)
    assert row["stability"]["7"]["attempts"] == 2
    assert row["stability"]["7"]["passes"] == 1
    assert row["stability"]["7"]["failures"] == 1
    assert row["stability"]["30"]["failures"] == 2
    assert row["stability"]["90"]["passes"] == 2
    assert row["stability"]["7"]["status"] == "INSUFFICIENT_DATA"
    assert row["retry_failed_runs"] == 2
    assert row["retry_recovered_runs"] == 1
    assert row["consecutive_failure_runs"] == 0
    assert row["last_success_at"] is not None
    assert row["review"]["classifier"] == "HUMAN"
    assert row["pending_review"] is False
    assert row["assigned_owner_id"] == owner.pk
    assert row["evidence"] == {
        "state": "AVAILABLE", "count": 1, "types": ["ASSERTION"], "failure_item_id": retry_items[0].pk
    }
    assert row["assertion_status"] == "NONE_RECORDED"
    assert "NO_EFFECTIVE_ASSERTIONS" in row["signals"]
    assert row["automated_action"] is False

    history = _client(owner).get(f"/api/quality-intelligence/failure-clusters/{cluster.pk}/history/")
    assert history.status_code == 200, history.data
    entry = history.data["results"][0]
    assert entry["run"]["id"] == retry_run.pk
    assert entry["failure"]["classifier"] == "HUMAN"
    assert entry["review_history"][0]["new_taxonomy"] == "TEST"
    assert entry["evidence"][0]["evidence_type"] == "ASSERTION"


def test_queue_marks_continuous_failures_and_long_unexecuted_without_inventing_signals():
    owner = User.objects.create_user(username="maintenance-signal-owner", password="pw")
    project = Project.objects.create(name="Maintenance signal project", owner=owner)
    now = timezone.now()
    failing_profile = _profile(project, "ui.checkout.locator", last_seen=now, fail_count=4, source="UI")
    latest_failure = None
    for days_ago in (4, 3, 2, 1):
        run, _items, failures = _run(
            project, failing_profile.test_key, days_ago=days_ago, outcomes=["FAIL"], source="UI"
        )
        latest_failure = failures[0]
        sync_failure_clusters(run)
    latest_failure.taxonomy_code = "TEST"
    latest_failure.subtype = "locator"
    latest_failure.rule_id = "QI-03A.TAXONOMY.LOCATOR"
    latest_failure.save(update_fields=["taxonomy_code", "subtype", "rule_id", "updated_at"])

    stale_profile = _profile(
        project,
        "api.legacy",
        last_seen=now - timedelta(days=100),
        source="API",
    )
    response = _client(owner).get("/api/quality-intelligence/maintenance/?days=90")
    assert response.status_code == 200, response.data
    rows = {row["profile"]["test_key"]: row for row in response.data["results"]}
    assert rows[failing_profile.test_key]["consecutive_failure_runs"] == 4
    assert "CONTINUOUS_FAILURE" in rows[failing_profile.test_key]["signals"]
    assert "LOCATOR_FAILURE" in rows[failing_profile.test_key]["signals"]
    assert rows[failing_profile.test_key]["pending_review"] is True
    assert rows[failing_profile.test_key]["assertion_status"] == "UNKNOWN"
    assert "NO_EFFECTIVE_ASSERTIONS" not in rows[failing_profile.test_key]["signals"]
    assert rows[stale_profile.test_key]["signals"] == ["LONG_UNEXECUTED"]
    assert rows[stale_profile.test_key]["impact_scope"] == "UNKNOWN"


def test_maintenance_queue_keeps_item_history_reads_batched_and_window_bounded():
    owner = User.objects.create_user(username="maintenance-batch-owner", password="pw")
    project = Project.objects.create(name="Maintenance batch project", owner=owner)
    now = timezone.now()
    profiles = [
        QualityTestProfile(
            source_type="API", project_type="PROJECT", project_id=str(project.pk),
            test_key=f"batch.case.{index}", name=f"batch.case.{index}",
            environment_fingerprint="staging", fail_count=1, last_seen_at=now,
        )
        for index in range(25)
    ]
    QualityTestProfile.objects.bulk_create(profiles)
    run_ids = [f"maintenance-batch-{index}" for index in range(25)]
    QualityRun.objects.bulk_create([
        QualityRun(
            source_type="API", source_scope="CASE", source_execution_id=run_id,
            project_type="PROJECT", project_id=str(project.pk), environment_fingerprint="staging",
            finished_at=now - timedelta(minutes=index),
        )
        for index, run_id in enumerate(run_ids)
    ])
    runs = {
        run.source_execution_id: run
        for run in QualityRun.objects.filter(source_type="API", source_execution_id__in=run_ids)
    }
    QualityRunItem.objects.bulk_create([
        QualityRunItem(
            run=runs[f"maintenance-batch-{index}"], source_item_type="CASE", test_key=f"batch.case.{index}",
            name=f"batch.case.{index}", outcome="FAIL", attempt=1,
            environment_fingerprint="staging",
        )
        for index in range(25)
    ])

    with CaptureQueriesContext(connection) as queries:
        response = _client(owner).get("/api/quality-intelligence/maintenance/?days=30&page_size=50")
    assert response.status_code == 200, response.data
    assert response.data["count"] == 25
    assert len(queries) < 16
    ranked_item_queries = [
        query["sql"] for query in queries
        if "quality_run_items" in query["sql"].lower() and "row_number" in query["sql"].lower()
    ]
    assert len(ranked_item_queries) == 1
    assert "<= 20" in ranked_item_queries[0]


def test_queue_and_cluster_history_keep_feature_and_project_access_boundaries():
    owner = User.objects.create_user(username="maintenance-scope-owner", password="pw")
    outsider = User.objects.create_user(username="maintenance-scope-outsider", password="pw")
    project = Project.objects.create(name="Private maintenance project", owner=owner)
    profile = _profile(project, "private.case", last_seen=timezone.now(), fail_count=1)
    run, _items, _failures = _run(project, profile.test_key, days_ago=1, outcomes=["FAIL"])
    cluster = sync_failure_clusters(run)[0]

    outsider_response = _client(outsider).get("/api/quality-intelligence/maintenance/?days=7")
    assert outsider_response.status_code == 200
    assert outsider_response.data["count"] == 0
    hidden_history = _client(outsider).get(f"/api/quality-intelligence/failure-clusters/{cluster.pk}/history/")
    assert hidden_history.status_code == 404
    assert _client(owner).get("/api/quality-intelligence/maintenance/?days=14").status_code == 400
    with override_settings(QUALITY_INTELLIGENCE_ENABLED=False):
        assert _client(owner).get("/api/quality-intelligence/maintenance/?days=7").status_code == 404
