#!/usr/bin/env python3
"""Run and summarize the trusted TestHub quality-loop pilot without losing failures."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


SUITES = {
    # A separately named portable check, not a substitute for the full CI matrix.
    "pr-regression": [
        "scripts/tests/test_ci_quality_loop.py", "scripts/tests/test_ci_quality_evidence.py",
        "apps/executions/tests/test_improvement_pilot.py", "apps/executions/tests/test_release_decision.py",
        "apps/executions/tests/test_failure_intelligence.py", "apps/executions/tests/test_dataset_lifecycle.py",
        "apps/requirement_analysis/tests/test_requirement_impact.py", "apps/requirement_analysis/tests/test_case_adoption.py",
        "apps/ui_automation/tests/test_reuse_impact_and_script_revisions.py",
        "apps/perf_testing/tests/test_performance_window.py",
    ],
    "backend": [
        "--ignore=apps/app_automation/tests/test_app_flow.py",
        "--ignore=apps/app_automation/tests/test_executor.py",
    ],
    "ci-token": ["apps/users/tests/test_ci_token.py"],
    "full": [],
}
MANAGED_FILES = (
    "junit.xml",
    "run-state.json",
    "import-response.json",
    "import-stderr.log",
    "gate-response.json",
    "gate-stderr.log",
)


class ReportError(ValueError):
    """A JUnit file is missing, malformed, or cannot prove complete collection."""


def stable_external_run_id(
    repository: str,
    run_id: str,
    attempt: str,
    suite: str,
    shard: str,
    platform: str = "github",
) -> str:
    if platform not in {"github", "gitlab"}:
        raise ValueError("platform is not allowlisted")
    repository_parts = repository.split("/")
    if not repository_parts or any(not re.fullmatch(r"[A-Za-z0-9_.-]+", part) for part in repository_parts):
        raise ValueError("repository must be a safe project path")
    if platform == "github" and len(repository_parts) != 2:
        raise ValueError("GitHub repository must be an owner/name slug")
    if not re.fullmatch(r"[1-9][0-9]*", run_id):
        raise ValueError("run id must be a positive integer")
    if not re.fullmatch(r"[1-9][0-9]*", attempt):
        raise ValueError("run attempt must be a positive integer")
    if suite not in SUITES:
        raise ValueError("suite is not allowlisted")
    if not re.fullmatch(r"[0-9]+", shard):
        raise ValueError("shard must be a non-negative integer")
    value = f"{platform}:{repository}:run:{run_id}:attempt:{attempt}:suite:{suite}:shard:{shard}"
    if len(value) > 255:
        raise ValueError("external run identity exceeds the TestHub limit")
    return value


def analyze_junit(path: Path, *, reject_skips: bool = False) -> dict[str, Any]:
    try:
        size_bytes = path.stat().st_size if path.is_file() else 0
    except OSError:
        raise ReportError("missing_or_empty") from None
    if size_bytes <= 0:
        raise ReportError("missing_or_empty")
    try:
        raw_xml = path.read_bytes()
        root = ET.fromstring(raw_xml)
    except (ET.ParseError, OSError):
        raise ReportError("malformed_xml") from None
    if root.tag not in {"testsuite", "testsuites"}:
        raise ReportError("unexpected_root")

    suites = [root] if root.tag == "testsuite" else root.findall(".//testsuite")
    cases = root.findall(".//testcase")
    declared_raw = root.get("tests")
    if declared_raw is None:
        declared_values = [suite.get("tests") for suite in suites]
        if not declared_values or any(value is None for value in declared_values):
            raise ReportError("missing_test_count")
        try:
            declared = sum(int(value) for value in declared_values if value is not None)
        except ValueError:
            raise ReportError("invalid_test_count") from None
    else:
        try:
            declared = int(declared_raw)
        except ValueError:
            raise ReportError("invalid_test_count") from None
    if declared <= 0 or declared != len(cases):
        raise ReportError("incomplete_test_count")

    failed = 0
    errors = 0
    skipped = 0
    for case in cases:
        has_failure = case.find("failure") is not None
        has_error = case.find("error") is not None
        if has_failure or has_error:
            failed += 1
        if has_error:
            errors += 1
        if case.find("skipped") is not None:
            skipped += 1
    if reject_skips and skipped:
        raise ReportError("skipped_tests")
    for key, actual in (("failures", failed - errors), ("errors", errors), ("skipped", skipped)):
        declarations = [root.get(key)] if root.get(key) is not None else [s.get(key) for s in suites]
        if declarations and all(value is not None for value in declarations):
            try:
                if sum(int(value) for value in declarations) != actual:
                    raise ReportError("inconsistent_outcomes")
            except ValueError as exc:
                raise ReportError("inconsistent_outcomes") from exc
    return {
        "valid": True,
        "tests": len(cases),
        "failures": failed - errors,
        "errors": errors,
        "failed": failed,
        "skipped": skipped,
        "passed": len(cases) - failed - skipped,
        "bytes": len(raw_xml),
        "sha256": hashlib.sha256(raw_xml).hexdigest(),
    }


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def _emit_output(path_value: str | None, values: dict[str, Any]) -> None:
    if not path_value:
        return
    with Path(path_value).open("a", encoding="utf-8") as handle:
        for key, value in values.items():
            if "\n" in str(value) or "\r" in str(value):
                raise ValueError("GitHub output values must be single-line")
            handle.write(f"{key}={value}\n")


def _terminate_process(process: subprocess.Popen[bytes]) -> int:
    if process.poll() is not None:
        return int(process.returncode)
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGTERM)
        else:
            process.terminate()
        return int(process.wait(timeout=10))
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
        return int(process.wait())
    except ProcessLookupError:
        return int(process.wait())


def run_suite(args: argparse.Namespace, *, isolated_runner=None) -> int:
    results_dir = Path(args.results_dir).resolve()
    results_dir.mkdir(parents=True, exist_ok=True)
    for name in MANAGED_FILES:
        (results_dir / name).unlink(missing_ok=True)

    external_run_id = stable_external_run_id(
        args.repository, args.run_id, args.attempt, args.suite, args.shard, getattr(args, "platform", "github"),
    )
    report_path = results_dir / "junit.xml"
    identity = {
        "platform": getattr(args, "platform", "github"),
        "repository": args.repository,
        "run_id": args.run_id,
        "attempt": args.attempt,
        "suite": args.suite,
        "shard": args.shard,
        "external_run_id": external_run_id,
        "build_reference": args.build_reference,
    }
    command = [sys.executable, "-m", "pytest", "-q", *SUITES[args.suite], f"--junitxml={report_path}"]
    process_exit_code: int | None = None
    process_exception: str | None = None
    timed_out = False
    try:
        if isolated_runner is not None:
            if args.suite != 'pr-regression':
                raise ValueError('Only the PR regression suite can run in the candidate sandbox')
            process_exit_code = isolated_runner(SUITES[args.suite], report_path, args.timeout_seconds)
        else:
            process = subprocess.Popen(command, cwd=Path(__file__).resolve().parents[1], start_new_session=(os.name == "posix"))
            try:
                process_exit_code = int(process.wait(timeout=args.timeout_seconds))
            except subprocess.TimeoutExpired:
                _terminate_process(process)
                raise
    except subprocess.TimeoutExpired:
        process_exit_code = 124
        timed_out = True
        process_exception = "TimeoutExpired"
    except OSError as exc:
        process_exception = type(exc).__name__

    try:
        report = analyze_junit(report_path)
        report_error = None
    except ReportError as exc:
        report = {"valid": False}
        report_error = str(exc)

    state = {
        "schema_version": 1,
        "identity": identity,
        "test_process": {
            "exit_code": process_exit_code,
            "exception": process_exception,
            "timed_out": timed_out,
        },
        "report": {**report, "path": str(report_path), "error": report_error},
        "import": {"status": "not_run", "exit_code": None},
        "gate": {"status": "not_run", "exit_code": None},
    }
    state_path = results_dir / "run-state.json"
    _write_json(state_path, state)
    _emit_output(args.github_output, {
        "report_valid": str(report.get("valid", False)).lower(),
        "report_path": str(report_path),
        "results_dir": str(results_dir),
        "external_run_id": external_run_id,
        "build_reference": args.build_reference,
    })
    print(
        "quality loop run captured: "
        f"exit_code={process_exit_code if process_exit_code is not None else 'unavailable'} "
        f"report_valid={str(report.get('valid', False)).lower()}"
    )
    return 0


def _load_state(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise ValueError("run state is unavailable") from None
    if not isinstance(value, dict) or type(value.get("schema_version")) is not int or value.get("schema_version") != 1:
        raise ValueError("run state is invalid")
    return value


def _save_state(path: Path, state: dict[str, Any]) -> None:
    _write_json(path, state)


def _json_object(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _positive_id(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value > 0:
        return value
    if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]*", value):
        return int(value)
    return None


def record_import(args: argparse.Namespace) -> int:
    state_path = Path(args.state)
    state = _load_state(state_path)
    response = _json_object(Path(args.response))
    job_id = _positive_id(response.get("job_id")) if response else None
    report = state.get('report', {})
    expected = state.get('identity', {}).get('external_run_id')
    passed = bool(
        args.exit_code == 0 and job_id is not None and expected
        and response.get('external_run_id') == expected and report.get('valid') is True
        and all(type(response.get(key)) is int and response[key] == report.get(source)
                for key, source in [('total', 'tests'), ('passed', 'passed'), ('skipped', 'skipped'), ('failed', 'failed')])
        and all(type(response.get(key)) is int and response[key] >= 0 for key in ('matched', 'unmatched'))
        and response['matched'] + response['unmatched'] == response['total']
    )
    imported = {
        "status": "passed" if passed else "failed",
        "exit_code": args.exit_code,
        "job_id": job_id if passed else None,
    }
    if passed and response is not None:
        for key in ("total", "passed", "failed", "matched", "unmatched"):
            value = response.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                imported[key] = value
    state["import"] = imported
    _save_state(state_path, state)
    _emit_output(args.github_output, {
        "import_status": imported["status"],
        "import_job_id": imported["job_id"] or "",
        "import_exit_code": args.exit_code,
    })
    print(f"quality loop import recorded: status={imported['status']}")
    return 0


def record_gate(args: argparse.Namespace) -> int:
    state_path = Path(args.state)
    state = _load_state(state_path)
    response = _json_object(Path(args.stdout))
    if response is None:
        response = _json_object(Path(args.stderr))
    passed = args.exit_code == 0 and response is not None and response.get("passed") is True
    gate = {
        "status": "passed" if passed else "failed",
        "exit_code": args.exit_code,
        "passed": response.get("passed") if response and isinstance(response.get("passed"), bool) else None,
    }
    state["gate"] = gate
    _save_state(state_path, state)
    _emit_output(args.github_output, {
        "gate_status": gate["status"],
        "gate_exit_code": args.exit_code,
    })
    print(f"quality loop gate recorded: status={gate['status']}")
    return 0


def _md(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ").replace("\r", " ")


class FeedbackValidationError(ValueError):
    """A PR/MR feedback check cannot prove its expected run evidence."""


def _feedback_template_path(value: str | None, platform: str) -> Path:
    repository_root = Path(__file__).resolve().parents[1]
    template_root = (repository_root / "scripts" / "ci-templates").resolve()
    default_name = f"{platform}-pr-quality-feedback.md"
    candidate = Path(value) if value else template_root / default_name
    if not candidate.is_absolute():
        candidate = repository_root / candidate
    resolved = candidate.resolve()
    try:
        resolved.relative_to(template_root)
    except ValueError:
        raise FeedbackValidationError("template_invalid") from None
    if not resolved.is_file():
        raise FeedbackValidationError("template_invalid")
    return resolved


def _render_feedback_template(template: str, values: dict[str, str]) -> str:
    field_names = set(re.findall(r"\{\{([a-z_]+)\}\}", template))
    required_fields = {"status", "repository", "sha", "run_id", "attempt", "suite", "shard", "external_run_id", "tests", "passed", "failed", "errors", "skipped", "reason"}
    if not required_fields.issubset(field_names):
        raise FeedbackValidationError("template_invalid")

    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in values:
            raise FeedbackValidationError("template_invalid")
        return values[key]

    rendered = re.sub(r"\{\{([a-z_]+)\}\}", replace, template)
    if "{{" in rendered or "}}" in rendered:
        raise FeedbackValidationError("template_invalid")
    return rendered.rstrip() + "\n"


def _feedback_state(args: argparse.Namespace) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        state = _load_state(Path(args.state))
    except ValueError:
        raise FeedbackValidationError("evidence_missing_or_invalid") from None

    identity = state.get("identity")
    process = state.get("test_process")
    report_state = state.get("report")
    if not all(isinstance(value, dict) for value in (identity, process, report_state)):
        raise FeedbackValidationError("evidence_missing_or_invalid")

    try:
        expected_run_id = str(int(args.run_id))
        expected_attempt = str(int(args.attempt))
        expected_external_run_id = stable_external_run_id(
            args.repository, expected_run_id, expected_attempt, args.suite, args.shard, args.platform,
        )
    except (ValueError, TypeError):
        raise FeedbackValidationError("expected_identity_invalid") from None

    expected_sha = args.sha.lower()
    if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", expected_sha):
        raise FeedbackValidationError("expected_identity_invalid")
    expected_identity = {
        "platform": args.platform,
        "repository": args.repository,
        "run_id": expected_run_id,
        "attempt": expected_attempt,
        "suite": args.suite,
        "shard": args.shard,
        "external_run_id": expected_external_run_id,
        "build_reference": expected_sha,
    }
    if any(identity.get(key) != value for key, value in expected_identity.items()):
        raise FeedbackValidationError("run_identity_mismatch")

    if any(key not in process for key in ("exit_code", "exception", "timed_out")):
        raise FeedbackValidationError("evidence_missing_or_invalid")
    if process.get("exit_code") != 0 or type(process.get("exit_code")) is not int:
        raise FeedbackValidationError("test_process_failed")
    if process.get("exception") is not None or process.get("timed_out") is not False:
        raise FeedbackValidationError("test_process_exception_or_timeout")
    if report_state.get("valid") is not True:
        raise FeedbackValidationError("junit_missing_or_invalid")

    try:
        actual_report = analyze_junit(Path(args.report), reject_skips=True)
    except (ReportError, OSError):
        raise FeedbackValidationError("junit_missing_or_invalid") from None
    report_keys = ("valid", "tests", "failures", "errors", "failed", "skipped", "passed")
    numeric_report_keys = report_keys[1:]
    if any(type(report_state.get(key)) is not int or report_state[key] != actual_report[key]
           for key in numeric_report_keys):
        raise FeedbackValidationError("junit_state_mismatch")
    if report_state.get('sha256') != actual_report['sha256']:
        raise FeedbackValidationError('junit_content_mismatch')
    report_state_path = report_state.get("path")
    if not isinstance(report_state_path, str) or Path(report_state_path).resolve() != Path(args.report).resolve():
        raise FeedbackValidationError("junit_path_mismatch")
    if actual_report["failed"] != 0 or actual_report["skipped"] != 0 or actual_report["passed"] <= 0:
        raise FeedbackValidationError("quality_gate_failed")

    imported = state.get("import")
    gate = state.get("gate")
    if not isinstance(imported, dict) or imported.get("status") != "not_run":
        raise FeedbackValidationError("unexpected_external_import_evidence")
    if not isinstance(gate, dict) or gate.get("status") != "not_run":
        raise FeedbackValidationError("unexpected_external_gate_evidence")
    return state, actual_report


def pr_feedback(args: argparse.Namespace) -> int:
    if not args.enabled:
        print("PR/MR status feedback is disabled")
        return 0

    reason = "evidence_missing_or_invalid"
    report = {"tests": 0, "passed": 0, "failed": 0, "errors": 0, "skipped": 0}
    passed = False
    try:
        _, report = _feedback_state(args)
        reason = "none"
        passed = True
    except FeedbackValidationError as exc:
        reason = str(exc)
        try:
            report = analyze_junit(Path(args.report))
        except (ReportError, OSError):
            pass

    values = {
        "status": "PASS" if passed else "FAIL",
        "repository": _md(args.repository),
        "sha": _md(args.sha),
        "run_id": _md(args.run_id),
        "attempt": _md(args.attempt),
        "suite": _md(args.suite),
        "shard": _md(args.shard),
        "external_run_id": _md(stable_external_run_id(
            args.repository, str(args.run_id), str(args.attempt), args.suite, args.shard, args.platform,
        )) if reason != "expected_identity_invalid" else "unavailable",
        "tests": str(report.get("tests", 0)),
        "passed": str(report.get("passed", 0)),
        "failed": str(report.get("failed", 0)),
        "errors": str(report.get("errors", 0)),
        "skipped": str(report.get("skipped", 0)),
        "reason": reason,
    }
    template_error = False
    try:
        template_path = _feedback_template_path(args.template, args.platform)
        summary = _render_feedback_template(template_path.read_text(encoding="utf-8"), values)
    except (FeedbackValidationError, OSError, UnicodeError):
        template_error = True
        values["status"] = "FAIL"
        values["reason"] = "template_invalid"
        summary = (
            "## TestHub PR/MR quality feedback: FAIL\n\n"
            f"Evidence validation failed (`{values['reason']}`).\n"
        )
    summary_path = Path(args.summary_file)
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(summary, encoding="utf-8")
    passed = passed and not template_error
    print(f"PR/MR status feedback: {'passed' if passed else 'failed'} ({values['reason']})")
    return 0 if passed else 1


def finalize(args: argparse.Namespace) -> int:
    state: dict[str, Any] | None = None
    try:
        state = _load_state(Path(args.state))
    except ValueError:
        pass
    identity = state.get("identity", {}) if state else {}
    process = state.get("test_process", {}) if state else {}
    report = state.get("report", {}) if state else {}
    imported = state.get("import", {}) if state else {}
    gate = state.get("gate", {}) if state else {}
    passed = bool(
        state
        and process.get("exit_code") == 0
        and process.get("exception") is None
        and report.get("valid") is True
        and process.get('timed_out') is False
        and report.get('failed') == 0 and report.get('passed', 0) > 0
        and report.get("skipped") == 0
        and imported.get("status") == "passed"
        and gate.get("status") == "passed"
        and gate.get("passed") is True
    )
    run_url = args.run_url or ""
    rows = [
        ("repository", identity.get("repository", "unavailable")),
        ("run / attempt", f"{identity.get('run_id', 'unavailable')} / {identity.get('attempt', 'unavailable')}"),
        ("suite / shard", f"{identity.get('suite', 'unavailable')} / {identity.get('shard', 'unavailable')}"),
        ("build", identity.get("build_reference", "unavailable")),
        ("external run ID", identity.get("external_run_id", "unavailable")),
        ("pytest exit code", process.get("exit_code", "unavailable")),
        ("pytest process exception", process.get("exception") or "none"),
        ("JUnit", (
            f"valid; tests={report.get('tests', 0)}, failures={report.get('failures', 0)}, "
            f"errors={report.get('errors', 0)}, skipped={report.get('skipped', 0)}"
            if report.get("valid") is True else f"invalid; reason={report.get('error', 'unavailable')}"
        )),
        ("import", (
            f"{imported.get('status', 'not_run')}; exit={imported.get('exit_code', 'unavailable')}; "
            f"job={imported.get('job_id', 'unavailable')}; matched={imported.get('matched', 'N/A')}; "
            f"unmatched={imported.get('unmatched', 'N/A')}"
        )),
        ("release gate", f"{gate.get('status', 'not_run')}; exit={gate.get('exit_code', 'unavailable')}"),
        ("artifact", f"testhub-quality-loop-{identity.get('run_id', 'unavailable')}-{identity.get('attempt', 'unavailable')}-{identity.get('suite', 'unavailable')}-shard-{identity.get('shard', 'unavailable')}"),
    ]
    lines = ["## TestHub quality-loop pilot", "", "| 项目 | 结果 |", "| --- | --- |"]
    lines.extend(f"| {_md(key)} | {_md(value)} |" for key, value in rows)
    lines.extend([
        "",
        f"**Overall:** {'PASS' if passed else 'FAIL'}",
        "",
        f"**Evidence:** [Actions run and artifacts]({run_url})" if run_url else "**Evidence:** 当前 Actions 运行产物",
        "",
        "摘要只包含运行身份、退出码和计数；JUnit 报告作为独立产物保存。",
    ])
    summary_path = Path(args.summary_file)
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    with summary_path.open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    _emit_output(args.github_output, {"final_status": "passed" if passed else "failed"})
    print(f"quality loop final status: {'passed' if passed else 'failed'}")
    return 0


def validate_junit(args: argparse.Namespace) -> int:
    try:
        report = analyze_junit(Path(args.report), reject_skips=args.reject_skips)
    except ReportError as exc:
        print(f"JUnit validation failed: {exc}", file=sys.stderr)
        return 1
    print(
        "JUnit validation passed: "
        f"tests={report['tests']} failures={report['failures']} errors={report['errors']} "
        f"skipped={report['skipped']}"
    )
    return 0


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run-suite")
    run.add_argument("--suite", choices=tuple(SUITES), required=True)
    run.add_argument("--platform", choices=("github", "gitlab"), default="github")
    run.add_argument("--repository", required=True)
    run.add_argument("--run-id", required=True)
    run.add_argument("--attempt", required=True)
    run.add_argument("--shard", default="0")
    run.add_argument("--build-reference", required=True)
    run.add_argument("--results-dir", required=True)
    run.add_argument("--timeout-seconds", type=int, default=2100)
    run.add_argument("--github-output", default=os.environ.get("GITHUB_OUTPUT"))
    run.set_defaults(func=run_suite)

    record = commands.add_parser("record-import")
    record.add_argument("--state", required=True)
    record.add_argument("--response", required=True)
    record.add_argument("--exit-code", type=int, required=True)
    record.add_argument("--github-output", default=os.environ.get("GITHUB_OUTPUT"))
    record.set_defaults(func=record_import)

    gate = commands.add_parser("record-gate")
    gate.add_argument("--state", required=True)
    gate.add_argument("--stdout", required=True)
    gate.add_argument("--stderr", required=True)
    gate.add_argument("--exit-code", type=int, required=True)
    gate.add_argument("--github-output", default=os.environ.get("GITHUB_OUTPUT"))
    gate.set_defaults(func=record_gate)

    done = commands.add_parser("finalize")
    done.add_argument("--state", required=True)
    done.add_argument("--summary-file", required=True)
    done.add_argument("--run-url", default="")
    done.add_argument("--github-output", default=os.environ.get("GITHUB_OUTPUT"))
    done.set_defaults(func=finalize)

    check = commands.add_parser("validate-junit")
    check.add_argument("--report", required=True)
    check.add_argument("--reject-skips", action="store_true")
    check.set_defaults(func=validate_junit)

    feedback = commands.add_parser("pr-feedback")
    feedback.add_argument("--platform", choices=("github", "gitlab"), required=True)
    feedback.add_argument("--state", required=True)
    feedback.add_argument("--report", required=True)
    feedback.add_argument("--repository", required=True)
    feedback.add_argument("--sha", required=True)
    feedback.add_argument("--run-id", required=True)
    feedback.add_argument("--attempt", required=True)
    feedback.add_argument("--suite", choices=tuple(SUITES), required=True)
    feedback.add_argument("--shard", default="0")
    feedback.add_argument("--summary-file", required=True)
    feedback.add_argument("--template")
    feedback.add_argument("--enabled", action="store_true", help="explicitly enable local PR/MR status feedback")
    feedback.set_defaults(func=pr_feedback)

    return root


def main() -> int:
    args = parser().parse_args()
    try:
        return int(args.func(args))
    except (OSError, ValueError) as exc:
        print(f"quality-loop helper failed: {type(exc).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
