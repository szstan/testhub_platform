"""Read-only adapter for imported JUnit and Allure CI result jobs."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .base import (
    ERROR,
    FAIL,
    INCONCLUSIVE,
    PASS,
    SKIP,
    BaseSourceAdapter,
    AdapterInputError,
    NormalizedItem,
    NormalizedRun,
    duration_ms,
    evidence,
    failure,
    finalize_run,
    load_by_id,
    outcome_for_items,
    payload,
    text,
    value,
)


_TERMINAL = frozenset({"COMPLETED", "FAILED", "PASSED", "CANCELLED"})
_STATUS_OUTCOMES = {
    "PASSED": PASS,
    "PASS": PASS,
    "FAILED": FAIL,
    "FAIL": FAIL,
    "SKIPPED": SKIP,
    "SKIP": SKIP,
    "BLOCKED": ERROR,
    "ERROR": ERROR,
}


def _models():
    from apps.executions.models import ExecutionJob

    return ExecutionJob


def _mapping(value_: Any) -> Mapping[str, Any]:
    return value_ if isinstance(value_, Mapping) else {}


def _count(value_: Any, default: int) -> int:
    try:
        return max(0, int(value_))
    except (TypeError, ValueError, OverflowError):
        return max(0, default)


class CiResultSourceAdapter(BaseSourceAdapter):
    """Normalize a terminal unified execution job imported from a CI report."""

    source_type = "CI"
    source_scope = "CASE"
    terminal_statuses = _TERMINAL
    adapter_version = "ci-import-1.0"

    def __init__(self, execution_id: Any = None, *, max_items: int = 5000) -> None:
        super().__init__(execution_id, max_items=max_items)

    def normalize(self, execution_id: Any = None) -> NormalizedRun:
        execution_id = self._resolve_execution_id(execution_id)
        ExecutionJob = _models()
        job = load_by_id(
            ExecutionJob.objects.select_related("project", "build", "final_attempt"),
            execution_id,
            source_type=self.source_type,
        )
        if text(value(job, "source_type", default=""), 32).lower() != "ci":
            raise AdapterInputError("CI result job required")
        status = self._ensure_terminal(job, execution_id)
        attempt = value(job, "final_attempt", default=None)
        if not attempt or attempt.job_id != job.pk or not attempt.is_final:
            raise AdapterInputError('CI job has no matching final attempt')
        steps = list(attempt.step_results.order_by("id")[: self.max_items])
        job_result = payload(value(job, "result", default={}) or {})
        job_result = _mapping(job_result)
        result_format = text(job_result.get("format", ""), 16).lower()
        source_run_id = text(job_result.get("external_run_id") or value(job, "source_id", default=""), 255)
        artifact = None
        if attempt is not None:
            artifact = attempt.artifacts.order_by("-id").first()

        warnings: list[str] = []
        if not steps:
            warnings.append("ci_result_items_unavailable")
        if artifact is None:
            warnings.append("ci_result_artifact_unavailable")

        items: list[NormalizedItem] = []
        normalized_evidence = []
        failures = []
        occurrences: dict[str, int] = {}
        snapshot_items = []
        for step in steps:
            result = payload(value(step, "result", default={}) or {})
            result = _mapping(result)
            case_key = text(value(step, "case_key", default=""), 255)
            if not case_key:
                case_key = text(value(step, "step_key", default=""), 255) or f"item:{step.pk}"
            occurrences[case_key] = occurrences.get(case_key, 0) + 1
            item_attempt = occurrences[case_key]
            source_status = text(result.get("source_status") or value(step, "status", default=""), 64).upper()
            outcome = _STATUS_OUTCOMES.get(source_status, INCONCLUSIVE)
            name = text(result.get("name") or case_key, 255)
            error_message = text(value(step, "error_message", default=""), 4096)
            metadata = payload(result.get("metadata", {}) or {})
            item_details = {
                "matched_testcase": bool(result.get("matched_testcase", False)),
                "metadata": metadata,
                "step_key": text(value(step, "step_key", default=""), 255),
                "error_type": text(value(step, "error_type", default=""), 64),
                "result_format": result_format,
            }
            item = NormalizedItem(
                test_key=case_key,
                outcome=outcome,
                source_item_type="CI_TESTCASE",
                source_item_id=str(value(step, "id", default="") or ""),
                name=name,
                source_status=source_status,
                attempt=item_attempt,
                duration_ms=value(step, "duration_ms", default=None),
                environment_fingerprint="unknown",
                details=item_details,
            )
            items.append(item)
            snapshot_items.append({
                "test_key": case_key,
                "attempt": item_attempt,
                "status": source_status,
                "duration_ms": item.duration_ms,
                "details": item_details,
                "error_message": error_message,
            })

            if artifact is not None:
                snippet = f"{result_format or 'CI'} result: {source_status or 'UNKNOWN'}"
                if item.duration_ms is not None:
                    snippet += f"; duration_ms={item.duration_ms}"
                if error_message:
                    snippet += f"; failure={error_message}"
                normalized_evidence.append(evidence(
                    "ALLURE" if result_format == "allure" else "ARTIFACT",
                    item_key=case_key,
                    snippet=snippet,
                    source_uri=f"result-import://artifact/{artifact.pk}",
                    source_field="ci_result_summary",
                    availability="REDACTED",
                    mime_type=text(value(artifact, "media_type", default=""), 128),
                    provenance={
                        "job_id": job.pk,
                        "item_occurrence": item_attempt,
                        "attempt_id": attempt.pk if attempt is not None else None,
                        "artifact_id": artifact.pk,
                        "content_sha256": text(value(artifact, "content_hash", default=""), 128),
                    },
                    captured_at=value(artifact, "created_at", default=None),
                ))
            elif error_message:
                normalized_evidence.append(evidence(
                    "LOG",
                    item_key=case_key,
                    snippet=error_message,
                    source_field="error_message",
                    provenance={"item_occurrence": item_attempt},
                    availability="REDACTED",
                ))

            if outcome in {FAIL, ERROR}:
                failures.append(failure(
                    error_message or f"CI test result is {source_status.lower() or 'failed'}",
                    item_key=case_key,
                    context={"result_format": result_format, "source_status": source_status},
                    phase="test_execution",
                    source_error_code=text(value(step, "error_type", default=""), 128),
                    stack_excerpt=error_message,
                    details={
                        "result_format": result_format,
                        "attempt": item_attempt,
                        "step_key": text(value(step, "step_key", default=""), 255),
                    },
                ))

        final_status = text(value(job, "final_status", default="") or status, 64).upper()
        result_hash = text(job_result.get("source_sha256", ""), 128)
        build_reference = text(value(job, "build_reference", default=""), 255)
        source_snapshot = {
            "job_id": job.pk,
            "project_id": str(value(job, "project_id", default="") or ""),
            "source_run_id": source_run_id,
            "build_reference": build_reference,
            "result_format": result_format,
            "result_sha256": result_hash,
            "source_status": final_status,
            "result_summary": job_result,
            "items": snapshot_items,
            "artifact": ({
                "id": artifact.pk,
                "content_sha256": value(artifact, "content_hash", default=""),
                "media_type": value(artifact, "media_type", default=""),
                "size_bytes": value(artifact, "size_bytes", default=None),
            } if artifact is not None else {}),
        }
        build = value(job, "build", default=None)
        summary = {
            "external_run_id": source_run_id,
            "build_reference": build_reference,
            "result_format": result_format,
            "result_sha256": result_hash,
            "total": _count(job_result.get("total"), len(items)),
            "passed": _count(job_result.get("passed"), sum(item.outcome == PASS for item in items)),
            "failed": _count(job_result.get("failed"), sum(item.outcome in {FAIL, ERROR} for item in items)),
            "skipped": _count(job_result.get("skipped"), sum(item.outcome == SKIP for item in items)),
        }
        normalized = NormalizedRun(
            source_type=self.source_type,
            source_scope=self.source_scope,
            source_execution_id=str(job.pk),
            project_type="PROJECT",
            project_id=str(value(job, "project_id", default="") or ""),
            source_asset_id=build_reference,
            source_asset_name=text(value(build, "name", default="") or build_reference, 255),
            source_status=final_status,
            started_at=value(attempt, "started_at", default=None),
            finished_at=value(attempt, "finished_at", default=None) or value(job, "finalized_at", default=None),
            duration_ms=duration_ms(
                value(attempt, "started_at", default=None),
                value(attempt, "finished_at", default=None),
            ),
            environment_fingerprint="unknown",
            outcome=outcome_for_items(items, final_status),
            quality_status="INGESTED",
            summary=summary,
            source_snapshot=source_snapshot,
            provenance={
                "source": "execution_result_import",
                "job_id": job.pk,
                "attempt_id": attempt.pk if attempt is not None else None,
                "build_id": value(job, "build_id", default=None),
                "artifact_id": artifact.pk if artifact is not None else None,
                "result_format": result_format,
                "result_sha256": result_hash,
                "project_type": "PROJECT",
                "project_id": str(value(job, "project_id", default="") or ""),
            },
            warnings=warnings,
            items=items,
            evidence=normalized_evidence,
            failures=failures,
        )
        return finalize_run(normalized)


CIResultSourceAdapter = CiResultSourceAdapter

__all__ = ["CiResultSourceAdapter", "CIResultSourceAdapter"]
