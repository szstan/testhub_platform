"""Regressions for the existing JUnit/Allure import to QI projection path."""

import json
from unittest.mock import patch

import pytest
from django.test import override_settings
from rest_framework.test import APIClient

from apps.executions.models import ExecutionJob
from apps.executions.result_import import ResultImportError, import_results
from apps.projects.models import Project
from apps.quality_intelligence.models import (
    QualityEvidence,
    QualityFailure,
    QualityRun,
    QualityRunItem,
    QualityRunStatus,
)
from apps.quality_intelligence.serializers import QualityBaselineWriteSerializer
from apps.users.models import User


@pytest.fixture
def ci_project(db):
    owner = User.objects.create_user(username="ci-quality-owner")
    member = User.objects.create_user(username="ci-quality-member")
    outsider = User.objects.create_user(username="ci-quality-outsider")
    project = Project.objects.create(name="CI quality project", owner=owner)
    project.members.add(member)
    return owner, member, outsider, project


def _junit_payload():
    return b'''<testsuite>
      <testcase classname="Checkout" name="Login" time="0.2">
        <properties><property name="external_ref" value="checkout.login"/></properties>
      </testcase>
      <testcase classname="Checkout" name="Reject payment" time="0.1">
        <failure message="Assertion failed: password=ci-private-value at C:\\private\\checkout.py" />
        <properties><property name="external_ref" value="checkout.reject-payment"/></properties>
      </testcase>
    </testsuite>'''


def test_ci_source_cannot_be_used_as_a_metric_baseline():
    serializer = QualityBaselineWriteSerializer(data={
        "source_type": "CI",
        "project_type": "PROJECT",
        "project_id": "17",
        "metric_key": "response_time_ms",
        "value": 100,
    })

    assert not serializer.is_valid()
    assert "source_type" in serializer.errors


@pytest.mark.django_db(transaction=True)
@override_settings(QUALITY_INTELLIGENCE_ENABLED=True)
def test_junit_import_projects_stable_failures_and_redacted_artifact_evidence(ci_project):
    owner, member, outsider, project = ci_project
    payload = _junit_payload()

    first = import_results(
        project=project,
        payload=payload,
        result_format="junit",
        external_run_id="github-run-001",
        requested_by=owner,
        build_reference="build-001",
        filename="junit-results.xml",
    )
    run = QualityRun.objects.get(source_type="CI", source_execution_id=str(first.job.pk))
    items = list(run.items.order_by("test_key"))

    assert first.created is True
    assert run.project_type == "PROJECT"
    assert run.project_id == str(project.pk)
    assert run.source_status == "FAILED"
    assert run.summary["result_format"] == "junit"
    assert [(item.test_key, item.outcome) for item in items] == [
        ("checkout.login", "PASS"),
        ("checkout.reject-payment", "FAIL"),
    ]
    quality_failure = QualityFailure.objects.get(run=run, item__test_key="checkout.reject-payment")
    assert quality_failure.taxonomy_code == "PRODUCT"
    assert quality_failure.classifier == "RULE"
    assert quality_failure.rule_id.endswith(".ASSERTION")
    assert QualityEvidence.objects.filter(run=run, availability="REDACTED").count() == 2

    stored = str(list(run.items.values("details")))
    stored += str(list(run.failures.values("message", "stack_excerpt", "details")))
    stored += str(list(run.evidence.values("snippet", "source_uri", "provenance")))
    assert "ci-private-value" not in stored
    assert r"C:\private\checkout.py" not in stored
    assert "result-import://artifact/" in stored

    from apps.api_testing.models import ApiProject

    ApiProject.objects.create(
        id=project.pk,
        name="Same-numbered API project",
        project_type="HTTP",
        status="IN_PROGRESS",
        owner=outsider,
    )

    owner_client = APIClient()
    owner_client.force_authenticate(owner)
    assert owner_client.get(f"/api/quality-intelligence/runs/{run.pk}/").status_code == 200

    member_client = APIClient()
    member_client.force_authenticate(member)
    assert member_client.get(f"/api/quality-intelligence/runs/{run.pk}/").status_code == 200

    outsider_client = APIClient()
    outsider_client.force_authenticate(outsider)
    assert outsider_client.get(f"/api/quality-intelligence/runs/{run.pk}/").status_code == 404
    assert outsider_client.get("/api/quality-intelligence/runs/").data["count"] == 0

    first_counts = (
        QualityRun.objects.count(),
        QualityRunItem.objects.count(),
        QualityFailure.objects.count(),
        QualityEvidence.objects.count(),
    )
    replay = import_results(
        project=project,
        payload=payload,
        result_format="junit",
        external_run_id="github-run-001",
        requested_by=owner,
        build_reference="build-001",
        filename="junit-results.xml",
    )
    replay_counts = (
        QualityRun.objects.count(),
        QualityRunItem.objects.count(),
        QualityFailure.objects.count(),
        QualityEvidence.objects.count(),
    )

    assert replay.created is False
    assert replay.job.pk == first.job.pk
    assert replay_counts == first_counts


@pytest.mark.django_db(transaction=True)
@override_settings(QUALITY_INTELLIGENCE_ENABLED=True)
def test_allure_import_projects_test_case_ids_and_allure_evidence(ci_project):
    owner, _member, _outsider, project = ci_project
    payload = json.dumps([{
        "name": "Payment rejects expired card",
        "fullName": "Checkout.Payment rejects expired card",
        "testCaseId": "checkout.expired-card",
        "historyId": "history-expired-card",
        "status": "failed",
        "statusDetails": {"message": "Assertion failed: authorization=allure-private-value"},
        "start": 1000,
        "stop": 1250,
    }]).encode("utf-8")

    imported = import_results(
        project=project,
        payload=payload,
        result_format="allure",
        external_run_id="github-allure-001",
        requested_by=owner,
    )
    run = QualityRun.objects.get(source_type="CI", source_execution_id=str(imported.job.pk))
    item = run.items.get()
    evidence = run.evidence.get()

    assert item.test_key == "checkout.expired-card"
    assert item.outcome == "FAIL"
    assert item.duration_ms == 250
    assert evidence.evidence_type == "ALLURE"
    assert evidence.availability == "REDACTED"
    assert "allure-private-value" not in evidence.snippet
    assert run.summary["result_format"] == "allure"


@pytest.mark.django_db(transaction=True)
@override_settings(QUALITY_INTELLIGENCE_ENABLED=True)
def test_projection_failure_is_audited_without_rejecting_execution_import(ci_project):
    owner, _member, _outsider, project = ci_project
    with patch(
        "apps.quality_intelligence.services.ci_import.ingest_source",
        side_effect=RuntimeError("token=must-not-be-persisted"),
    ):
        imported = import_results(
            project=project,
            payload=b'<testsuite><testcase name="healthy" /></testsuite>',
            result_format="junit",
            external_run_id="github-projection-error",
            requested_by=owner,
            build_reference="password=private-ci-build",
        )

    imported.job.refresh_from_db()
    run = QualityRun.objects.get(source_type="CI", source_execution_id=str(imported.job.pk))
    assert imported.created is True
    assert imported.job.status == "passed"
    assert imported.job.final_attempt_id is not None
    assert run.quality_status == QualityRunStatus.FAILED
    assert run.warnings == ["ci_projection_failed"]
    assert "must-not-be-persisted" not in str(run.summary)
    assert "must-not-be-persisted" not in str(run.provenance)
    assert "private-ci-build" not in run.source_asset_id
    assert "private-ci-build" not in run.source_asset_name


@pytest.mark.django_db(transaction=True)
@override_settings(QUALITY_INTELLIGENCE_ENABLED=False)
def test_quality_flag_disabled_keeps_existing_import_without_projection(ci_project):
    owner, _member, _outsider, project = ci_project
    imported = import_results(
        project=project,
        payload=b'<testsuite><testcase name="healthy" /></testsuite>',
        result_format="junit",
        external_run_id="github-quality-disabled",
        requested_by=owner,
    )

    assert imported.created is True
    assert ExecutionJob.objects.filter(pk=imported.job.pk).exists()
    assert not QualityRun.objects.exists()


@pytest.mark.django_db(transaction=True)
@override_settings(QUALITY_INTELLIGENCE_ENABLED=True)
def test_invalid_report_does_not_create_execution_or_quality_run(ci_project):
    owner, _member, _outsider, project = ci_project

    with pytest.raises(ResultImportError):
        import_results(
            project=project,
            payload=b"not XML",
            result_format="junit",
            external_run_id="github-invalid-report",
            requested_by=owner,
        )

    assert not ExecutionJob.objects.filter(project=project).exists()
    assert not QualityRun.objects.exists()
