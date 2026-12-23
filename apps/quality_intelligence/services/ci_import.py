"""Automatic, failure-isolated projection for imported CI result jobs."""

from __future__ import annotations

import logging
from typing import Any

from django.conf import settings

from apps.quality_intelligence.adapters.base import text
from apps.quality_intelligence.models import QualityRun, QualityRunStatus
from apps.quality_intelligence.services.ingestion import IngestionResult, ingest_source

logger = logging.getLogger(__name__)


def _record_projection_failure(job_id: Any, error: Exception) -> None:
    """Persist a safe audit row when the derived projection cannot be built."""

    from apps.executions.models import ExecutionJob

    job = ExecutionJob.objects.filter(pk=job_id, source_type="ci").first()
    if job is None:
        return
    error_type = error.__class__.__name__[:128]
    build_reference = text(job.build_reference or "", 255)
    QualityRun.objects.get_or_create(
        source_type="CI",
        source_execution_id=str(job.pk),
        defaults={
            "source_scope": "CASE",
            "project_type": "PROJECT",
            "project_id": str(job.project_id),
            "source_asset_id": build_reference[:128],
            "source_asset_name": build_reference,
            "source_status": str(job.final_status or job.status or "")[:64],
            "quality_status": QualityRunStatus.FAILED,
            "environment_fingerprint": "unknown",
            "adapter_version": "ci-import-1.0",
            "summary": {"projection_error_type": error_type},
            "provenance": {
                "source": "execution_result_import",
                "job_id": job.pk,
                "project_type": "PROJECT",
                "project_id": str(job.project_id),
                "projection_error_type": error_type,
            },
            "warnings": ["ci_projection_failed"],
        },
    )


def ingest_ci_job(job_id: Any) -> IngestionResult | None:
    """Project an imported execution job when the existing QI flag is enabled.

    Projection failures are recorded without changing the durable execution job
    or the HTTP result-import success. Existing successful projections are never
    overwritten by this fallback audit row.
    """

    if not getattr(settings, "QUALITY_INTELLIGENCE_ENABLED", False):
        return None
    try:
        return ingest_source("CI", job_id, allow_missing=False)
    except Exception as exc:
        try:
            _record_projection_failure(job_id, exc)
        except Exception as audit_exc:  # the source import remains authoritative
            logger.error(
                "CI quality projection audit failed for job_id=%s error_type=%s",
                job_id,
                audit_exc.__class__.__name__,
            )
        logger.error(
            "CI quality projection failed for job_id=%s error_type=%s",
            job_id,
            exc.__class__.__name__,
        )
        return None


__all__ = ["ingest_ci_job"]
