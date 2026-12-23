"""Import JUnit and Allure results into the unified execution domain."""

from __future__ import annotations

import hashlib
import io
import json
import logging
import math
import re
import xml.etree.ElementTree as ET

from defusedxml import ElementTree as safe_xml
from defusedxml.common import DefusedXmlException
from dataclasses import dataclass
from typing import Any, Iterable

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.testcases.models import TestCase

from .models import (
    ExecutionArtifact,
    ExecutionAttempt,
    ExecutionBuild,
    ExecutionJob,
    ExecutionStepResult,
)
from .result_events import redact_result_payload
from .state_machine import AttemptStatus, ErrorType, ExecutionStatus, StepStatus

MAX_IMPORT_BYTES = 20 * 1024 * 1024
MAX_CASES = 5000
MAX_IMPORT_NODES = 500_000
MAX_IMPORT_DEPTH = 128
SUPPORTED_FORMATS = {"junit", "allure"}

logger = logging.getLogger(__name__)


def _project_quality_after_import(job_id: int) -> None:
    """Keep QI projection best-effort after the execution import commits."""

    if not getattr(settings, "QUALITY_INTELLIGENCE_ENABLED", False):
        return
    try:
        from apps.quality_intelligence.services.ci_import import ingest_ci_job

        ingest_ci_job(job_id)
    except Exception as exc:
        logger.error(
            "CI quality projection failed for job_id=%s error_type=%s",
            job_id,
            exc.__class__.__name__,
        )


def _schedule_quality_projection(job_id: int) -> None:
    transaction.on_commit(
        lambda: _project_quality_after_import(job_id),
        robust=True,
    )


class ResultImportError(ValueError):
    """Raised when an external result payload cannot be imported safely."""


@dataclass(frozen=True)
class ImportedCase:
    case_key: str
    name: str
    status: str
    duration_ms: int | None = None
    error_message: str = ""
    metadata: dict[str, Any] | None = None


@dataclass(frozen=True)
class ImportSummary:
    job: ExecutionJob
    created: bool
    total: int
    passed: int
    failed: int
    skipped: int
    matched: int
    unmatched: int
    format: str
    external_run_id: str


def _text(value: Any, limit: int = 4000) -> str:
    return str(value or "").strip()[:limit]


def _bounded_key(value: str) -> str:
    value = _text(value, 1000) or "unnamed"
    if len(value) <= 255:
        return value
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]
    return f"{value[:238]}-{digest}"


def _status(value: Any) -> str:
    value = str(value or "").strip().lower()
    if value in {"passed", "pass", "success", "successful"}:
        return "passed"
    if value in {"skipped", "skip", "pending", "disabled"}:
        return "skipped"
    if value in {"blocked", "unknown"}:
        return "blocked"
    return "failed"


def _junit_duration_ms(value: Any) -> int | None:
    if value is None or not str(value).strip():
        return None
    try:
        seconds = float(value)
    except (TypeError, ValueError) as exc:
        raise ResultImportError("JUnit testcase time 必须是有限非负秒数") from exc
    if not math.isfinite(seconds) or seconds < 0 or seconds > 86_400:
        raise ResultImportError("JUnit testcase time 必须是 24 小时以内的有限非负秒数")
    return int(round(seconds * 1000))


def _allure_duration_ms(start: Any, stop: Any) -> int | None:
    if start is None or stop is None:
        return None
    try:
        if isinstance(start, bool) or isinstance(stop, bool):
            raise ValueError
        if isinstance(start, float) and (not math.isfinite(start) or not start.is_integer()):
            raise ValueError
        if isinstance(stop, float) and (not math.isfinite(stop) or not stop.is_integer()):
            raise ValueError
        start_ms = int(start)
        stop_ms = int(stop)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ResultImportError("Allure start/stop 必须是有限整数毫秒") from exc
    duration_ms = stop_ms - start_ms
    if duration_ms < 0 or duration_ms > 86_400_000:
        raise ResultImportError("Allure duration 必须是 24 小时以内的非负毫秒数")
    return duration_ms


def _xml_local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _junit_nodes(payload: bytes):
    # Stop while parsing, not after allocating every testcase in a large report.
    count = depth = nodes = 0
    try:
        for event, node in safe_xml.iterparse(io.BytesIO(payload), events=('start', 'end'), forbid_dtd=True):
            if event == 'start':
                nodes += 1 + len(node.attrib)
                depth += 1
                if nodes > MAX_IMPORT_NODES or depth > MAX_IMPORT_DEPTH:
                    raise ResultImportError('JUnit XML 结构超过限制')
                if _xml_local_name(node.tag) == 'testcase':
                    count += 1
                    if count > MAX_CASES:
                        raise ResultImportError(f'结果文件最多支持 {MAX_CASES} 条测试用例')
            else:
                depth -= 1
                if _xml_local_name(node.tag) == 'testcase':
                    yield node
                    node.clear()
    except (ET.ParseError, DefusedXmlException, LookupError, UnicodeError) as exc:
        raise ResultImportError('JUnit XML 无法解析') from exc


def parse_junit(payload: bytes) -> list[ImportedCase]:
    cases: list[ImportedCase] = []
    for node in _junit_nodes(payload):
        name = _text(node.attrib.get("name"), 500) or "unnamed"
        classname = _text(node.attrib.get("classname"), 500)
        external_ref = ""
        for child in node:
            if _xml_local_name(child.tag) != "properties":
                continue
            for prop in child:
                if _xml_local_name(prop.tag) == "property" and str(prop.attrib.get("name", "")).lower() in {
                    "external_ref", "automation_key", "testcase_id", "test_id"
                }:
                    external_ref = _text(prop.attrib.get("value"), 255)
                    break
        status = "passed"
        message = ""
        for child in node:
            child_name = _xml_local_name(child.tag)
            if child_name in {"failure", "error"}:
                status = "failed"
                message = _text(child.attrib.get("message") or child.text)
                break
            if child_name == "skipped":
                status = "skipped"
        case_key = external_ref or (f"{classname}::{name}" if classname else name)
        cases.append(ImportedCase(
            case_key=_bounded_key(case_key),
            name=name,
            status=status,
            duration_ms=_junit_duration_ms(node.attrib.get("time")),
            error_message=message,
            metadata={"classname": classname} if classname else {},
        ))
    return _limit_cases(cases)


_JSON_STRUCTURE = re.compile(r'["{}\[\],]')


def _check_allure_budget(source: str) -> None:
    """Bound collection sizes before json.loads; leave syntax validation to JSON."""
    pos = depth = nodes = 0
    key = None
    result_depth = None
    commas = 0
    while match := _JSON_STRUCTURE.search(source, pos):
        pos = match.end()
        nodes += 1
        if nodes > MAX_IMPORT_NODES:
            raise ResultImportError('Allure JSON 结构超过限制')
        token = match[0]
        if token == '"':
            text, pos = json.decoder.scanstring(source, pos)
            if depth == 1:
                key = text
        elif token in '[{':
            if token == '[' and (depth == 0 or (depth == 1 and key in ('items', 'results'))):
                result_depth, commas = depth + 1, 0
            depth += 1
            if depth > MAX_IMPORT_DEPTH:
                raise ResultImportError('Allure JSON 嵌套过深')
        elif token in ']}':
            if depth == result_depth:
                result_depth = None
            depth -= 1
        elif depth == result_depth:
            commas += 1
            if commas >= MAX_CASES:
                raise ResultImportError(f'结果文件最多支持 {MAX_CASES} 条测试用例')


def parse_allure(payload: bytes) -> list[ImportedCase]:
    try:
        source = payload.decode('utf-8')
        _check_allure_budget(source)
        value = json.loads(source)
    except ResultImportError:
        raise
    except (ValueError, RecursionError) as exc:
        raise ResultImportError("Allure JSON 无法解析") from exc
    if isinstance(value, dict):
        value = value.get('results', value.get('items', [value]))
    if not isinstance(value, list):
        raise ResultImportError("Allure JSON 必须是结果数组或包含 results 的对象")

    cases: list[ImportedCase] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        name = _text(item.get("name") or item.get("fullName"), 500) or "unnamed"
        external_ref = _text(
            item.get("testCaseId") or item.get("external_ref") or item.get("automation_key"),
            255,
        )
        case_key = external_ref or _text(item.get("historyId") or item.get("fullName") or name, 1000)
        details = item.get("statusDetails") or {}
        if not isinstance(details, dict):
            details = {}
        duration_ms = _allure_duration_ms(item.get("start"), item.get("stop"))
        cases.append(ImportedCase(
            case_key=_bounded_key(case_key),
            name=name,
            status=_status(item.get("status")),
            duration_ms=duration_ms,
            error_message=_text(details.get("message") or details.get("trace")),
            metadata={
                "full_name": _text(item.get("fullName"), 500),
                "history_id": _text(item.get("historyId"), 255),
            },
        ))
    return _limit_cases(cases)


def _limit_cases(cases: Iterable[ImportedCase]) -> list[ImportedCase]:
    values = list(cases)
    if not values:
        raise ResultImportError("结果文件中没有测试用例")
    if len(values) > MAX_CASES:
        raise ResultImportError(f"结果文件最多支持 {MAX_CASES} 条测试用例")
    return values


def parse_results(payload: bytes, result_format: str) -> list[ImportedCase]:
    if len(payload) > MAX_IMPORT_BYTES:
        raise ResultImportError("结果文件不能超过 20MB")
    result_format = str(result_format or "").strip().lower()
    if result_format not in SUPPORTED_FORMATS:
        raise ResultImportError("format 必须是 junit 或 allure")
    if result_format == "junit":
        return parse_junit(payload)
    return parse_allure(payload)


def _job_status(cases: list[ImportedCase]) -> str:
    if any(item.status == "failed" for item in cases):
        return ExecutionStatus.FAILED
    if any(item.status in {"skipped", "blocked"} for item in cases):
        return ExecutionStatus.COMPLETED
    return ExecutionStatus.PASSED


def _import_idempotency_key(result_format: str, external_run_id: str) -> str:
    digest = hashlib.sha256(f'{result_format}:{external_run_id}'.encode('utf-8')).hexdigest()
    return f'result-import:{digest}'


def _legacy_import_idempotency_key(result_format: str, external_run_id: str) -> str:
    return f'result-import:{result_format}:{external_run_id}'


def _step_idempotency_key(import_key: str, case_key: str, instance_index: int = 1) -> str:
    digest = hashlib.sha256(f'{import_key}:{case_key}:{instance_index}'.encode('utf-8')).hexdigest()
    return f'result-step:{digest}'


def import_results(*, project, payload: bytes, result_format: str, external_run_id: str,
                   requested_by=None, build_reference: str = "", filename: str = "results") -> ImportSummary:
    external_run_id = _text(external_run_id, 255)
    if not external_run_id:
        raise ResultImportError("external_run_id 不能为空")
    cases = parse_results(payload, result_format)
    result_format = str(result_format).strip().lower()
    payload_hash = hashlib.sha256(payload).hexdigest()
    idempotency_key = _import_idempotency_key(result_format, external_run_id)

    with transaction.atomic():
        legacy_key = _legacy_import_idempotency_key(result_format, external_run_id)
        legacy_job = None
        if len(legacy_key) <= 128:
            legacy_job = ExecutionJob.objects.filter(
                project=project, idempotency_key=legacy_key
            ).first()
            if legacy_job is not None:
                idempotency_key = legacy_key

        build = None
        if build_reference:
            build, _ = ExecutionBuild.objects.get_or_create(
                project=project,
                build_number=build_reference,
                defaults={
                    "name": build_reference,
                    "status": "pending",
                    "created_by": requested_by,
                },
            )
        if legacy_job is not None:
            job, created = legacy_job, False
        else:
            job, created = ExecutionJob.objects.create_idempotent(
                project=project,
                idempotency_key=idempotency_key,
                requested_by=requested_by,
                defaults={
                    "source_type": "ci",
                    "source_id": external_run_id,
                    "build": build,
                    "build_reference": build_reference,
                    "trigger": "ci",
                    "status": ExecutionStatus.PENDING,
                },
            )
        if not created:
            existing_hash = str((job.result or {}).get('source_sha256') or '')
            if not existing_hash:
                raise ResultImportError('旧结果缺少 payload hash，无法安全重放')
            if existing_hash != payload_hash:
                raise ResultImportError('相同 external_run_id 的结果内容不一致')
            summary = job.result or {}
            _schedule_quality_projection(job.pk)
            return ImportSummary(
                job=job,
                created=False,
                total=int(summary.get("total", 0)),
                passed=int(summary.get("passed", 0)),
                failed=int(summary.get("failed", 0)),
                skipped=int(summary.get("skipped", 0)),
                matched=int(summary.get("matched", 0)),
                unmatched=int(summary.get("unmatched", 0)),
                format=result_format,
                external_run_id=external_run_id,
            )

        job.transition_to(ExecutionStatus.QUEUED)
        job.transition_to(ExecutionStatus.RUNNING)
        attempt, _ = job.create_attempt(worker="result-import")
        attempt.transition_to(AttemptStatus.RUNNING)

        matched = 0
        case_keys = {item.case_key for item in cases}
        matched_case_keys = set(TestCase.objects.filter(
            project=project,
            external_ref__in=case_keys,
        ).values_list("external_ref", flat=True))
        occurrence_counts: dict[str, int] = {}
        step_rows = []
        for item in cases:
            instance_index = occurrence_counts.get(item.case_key, 0) + 1
            occurrence_counts[item.case_key] = instance_index
            testcase_exists = item.case_key in matched_case_keys
            matched += int(testcase_exists)
            step = ExecutionStepResult.objects.create(
                attempt=attempt,
                case_key=item.case_key,
                step_key="test" if instance_index == 1 else f"test:{instance_index}",
                idempotency_key=_step_idempotency_key(idempotency_key, item.case_key, instance_index),
                result=redact_result_payload({
                    "name": item.name,
                    "source_status": item.status,
                    "matched_testcase": testcase_exists,
                    "metadata": redact_result_payload(item.metadata or {}),
                }),
                error_message=redact_result_payload(item.error_message),
                error_type=ErrorType.ASSERTION if item.status == "failed" else "",
                duration_ms=item.duration_ms,
            )
            if item.status == "skipped":
                step.transition_to(StepStatus.SKIPPED)
            else:
                step.transition_to(StepStatus.RUNNING)
                step.transition_to(StepStatus.PASSED if item.status == "passed" else StepStatus.FAILED)
            step_rows.append(step)

        failed = sum(item.status == "failed" for item in cases)
        skipped = sum(item.status in {"skipped", "blocked"} for item in cases)
        passed = sum(item.status == "passed" for item in cases)
        final_status = _job_status(cases)
        summary = redact_result_payload({
            "format": result_format,
            "external_run_id": external_run_id,
            "filename": _text(filename, 255),
            "total": len(cases),
            "passed": passed,
            "failed": failed,
            "skipped": skipped,
            "matched": matched,
            "unmatched": len(cases) - matched,
            "source_sha256": payload_hash,
        })
        attempt.result = summary
        attempt.is_final = True
        attempt.save(update_fields=["result", "is_final", "updated_at"])
        attempt.transition_to(AttemptStatus.PASSED if final_status == ExecutionStatus.PASSED else (
            AttemptStatus.FAILED if final_status == ExecutionStatus.FAILED else AttemptStatus.COMPLETED
        ))
        job.result = summary
        job.final_result = summary
        job.final_attempt = attempt
        job.final_status = final_status
        job.save(update_fields=["result", "final_result", "final_attempt", "final_status", "updated_at"])
        job.transition_to(final_status)
        ExecutionArtifact.objects.create(
            job=job,
            attempt=attempt,
            idempotency_key=f"result-artifact:{job.pk}:{attempt.pk}:{payload_hash[:32]}",
            uri=f"result-import://{result_format}/{external_run_id}/{_text(filename, 255)}",
            content_hash=payload_hash,
            media_type="application/xml" if result_format == "junit" else "application/json",
            size_bytes=len(payload),
            metadata=redact_result_payload({"format": result_format, "external_run_id": external_run_id}),
        )
        if build is not None:
            build.status = "failed" if failed else "passed"
            build.save(update_fields=["status", "updated_at"])

    _schedule_quality_projection(job.pk)
    return ImportSummary(
        job=job,
        created=True,
        total=len(cases),
        passed=passed,
        failed=failed,
        skipped=skipped,
        matched=matched,
        unmatched=len(cases) - matched,
        format=result_format,
        external_run_id=external_run_id,
    )
