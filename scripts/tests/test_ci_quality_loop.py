import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import ci_quality_loop
from scripts import ci_mysql_regression


def write_report(path: Path, xml: str) -> Path:
    path.write_text(xml, encoding="utf-8")
    return path


def test_mysql_suite_targets_locking_cancellation_assets_user_scope_and_json():
    selected = set(ci_mysql_regression.MYSQL_TESTS)

    assert any("suite_move_blocks_concurrent_add" in target for target in selected)
    assert any("case_cancel_waits_for_committed_request_acceptance" in target for target in selected)
    assert any("test_separate_writer_cannot_save_into_plan_removal" in target for target in selected)
    assert any("test_revision_sequence_serializes_concurrent_parent_updates" in target for target in selected)
    assert any("test_report_creation_requires_write" in target for target in selected)
    assert any("test_mysql_simultaneous_registrations_with_same_phone" in target for target in selected)
    assert any("test_mysql_search_keeps_exact_json_tag_match" in target for target in selected)
    assert any("test_mysql_collation_equal_phone_numbers" in target for target in selected)


def test_stable_identity_separates_repository_attempt_suite_and_shard():
    first = ci_quality_loop.stable_external_run_id("org/repo", "123", "1", "backend", "0")
    retry = ci_quality_loop.stable_external_run_id("org/repo", "123", "2", "backend", "0")
    suite = ci_quality_loop.stable_external_run_id("org/repo", "123", "1", "full", "0")
    shard = ci_quality_loop.stable_external_run_id("org/repo", "123", "1", "backend", "1")
    other_repo = ci_quality_loop.stable_external_run_id("other/repo", "123", "1", "backend", "0")

    assert len({first, retry, suite, shard, other_repo}) == 5
    assert first == ci_quality_loop.stable_external_run_id("org/repo", "123", "1", "backend", "0")


def test_valid_failed_junit_is_importable_evidence(tmp_path):
    report_path = write_report(
        tmp_path / "junit.xml",
        '<testsuites tests="3" failures="1" errors="0" skipped="1">'
        '<testsuite name="suite" tests="3" failures="1" errors="0" skipped="1">'
        '<testcase name="ok"/><testcase name="broken"><failure message="failed"/></testcase>'
        '<testcase name="not-run"><skipped/></testcase></testsuite></testsuites>',
    )

    report = ci_quality_loop.analyze_junit(report_path)

    assert report == {
        "valid": True,
        "tests": 3,
        "failures": 1,
        "errors": 0,
        "failed": 1,
        "skipped": 1,
        "passed": 1,
        "bytes": report_path.stat().st_size,
        "sha256": ci_quality_loop.hashlib.sha256(report_path.read_bytes()).hexdigest(),
    }


def test_junit_rejects_empty_malformed_and_incomplete_results(tmp_path):
    empty = tmp_path / "empty.xml"
    empty.write_text("", encoding="utf-8")
    malformed = write_report(tmp_path / "malformed.xml", "<testsuite")
    incomplete = write_report(tmp_path / "incomplete.xml", '<testsuite tests="2"><testcase name="one"/></testsuite>')
    no_cases = write_report(tmp_path / "no-cases.xml", '<testsuite tests="0"/>')

    for report_path in (empty, malformed, incomplete, no_cases):
        with pytest.raises(ci_quality_loop.ReportError):
            ci_quality_loop.analyze_junit(report_path)


def test_mysql_mode_rejects_any_skipped_test(tmp_path):
    report_path = write_report(
        tmp_path / "skipped.xml",
        '<testsuite tests="1" skipped="1"><testcase name="mysql-only"><skipped/></testcase></testsuite>',
    )

    with pytest.raises(ci_quality_loop.ReportError, match="skipped_tests"):
        ci_quality_loop.analyze_junit(report_path, reject_skips=True)


def test_run_suite_clears_old_report_and_keeps_nonzero_pytest_code(monkeypatch, tmp_path):
    results_dir = tmp_path / "run"
    results_dir.mkdir()
    stale_report = write_report(results_dir / "junit.xml", '<testsuite tests="1"><testcase name="stale"/></testsuite>')
    (results_dir / "run-state.json").write_text('{"old": true}', encoding="utf-8")
    output_path = tmp_path / "github-output"
    output_path.write_text("", encoding="utf-8")
    report_xml = '<testsuite tests="1" failures="1"><testcase name="current"><failure/></testcase></testsuite>'

    class FakeProcess:
        pid = 100

        def wait(self, timeout):
            assert not stale_report.exists()
            report_argument = next(value for value in captured_command if value.startswith("--junitxml="))
            Path(report_argument.split("=", 1)[1]).write_text(report_xml, encoding="utf-8")
            return 1

    captured_command = []

    def fake_popen(command, **kwargs):
        captured_command.extend(command)
        return FakeProcess()

    monkeypatch.setattr(ci_quality_loop.subprocess, "Popen", fake_popen)
    args = SimpleNamespace(
        results_dir=str(results_dir),
        repository="org/repo",
        run_id="123",
        attempt="2",
        suite="backend",
        shard="0",
        build_reference="abc123",
        timeout_seconds=60,
        github_output=str(output_path),
    )

    assert ci_quality_loop.run_suite(args) == 0
    state = json.loads((results_dir / "run-state.json").read_text(encoding="utf-8"))
    outputs = output_path.read_text(encoding="utf-8")

    assert state["test_process"]["exit_code"] == 1
    assert state["report"]["valid"] is True
    assert state["report"]["failed"] == 1
    assert state["identity"]["external_run_id"].endswith("attempt:2:suite:backend:shard:0")
    assert "report_valid=true" in outputs
    assert not (results_dir / "import-response.json").exists()


def test_import_requires_exit_zero_and_a_positive_job_id(tmp_path):
    state_path = tmp_path / "run-state.json"
    state_path.write_text(json.dumps({"schema_version": 1, "import": {}}), encoding="utf-8")
    response_path = write_report(tmp_path / "import.json", '{"job_id": 42, "total": 3}')
    output_path = tmp_path / "outputs"
    output_path.write_text("", encoding="utf-8")
    args = SimpleNamespace(
        state=str(state_path), response=str(response_path), exit_code=2, github_output=str(output_path),
    )

    assert ci_quality_loop.record_import(args) == 0
    state = json.loads(state_path.read_text(encoding="utf-8"))

    assert state["import"]["status"] == "failed"
    assert state["import"]["job_id"] is None
    assert "import_status=failed" in output_path.read_text(encoding="utf-8")


def test_finalize_never_passes_after_pytest_failure(tmp_path):
    state_path = tmp_path / "run-state.json"
    state_path.write_text(json.dumps({
        "schema_version": 1,
        "identity": {"repository": "org/repo", "run_id": "1", "attempt": "1", "suite": "backend", "shard": "0", "build_reference": "abc"},
        "test_process": {"exit_code": 1, "exception": None},
        "report": {"valid": True, "tests": 1, "failures": 1, "errors": 0, "skipped": 0},
        "import": {"status": "passed", "exit_code": 0, "job_id": 7},
        "gate": {"status": "passed", "exit_code": 0, "passed": True},
    }), encoding="utf-8")
    summary_path = tmp_path / "summary.md"
    output_path = tmp_path / "outputs"
    output_path.write_text("", encoding="utf-8")

    assert ci_quality_loop.finalize(SimpleNamespace(
        state=str(state_path), summary_file=str(summary_path), run_url="", github_output=str(output_path),
    )) == 0

    assert "**Overall:** FAIL" in summary_path.read_text(encoding="utf-8")
    assert "final_status=failed" in output_path.read_text(encoding="utf-8")


def test_finalize_never_passes_with_skipped_tests_even_when_gate_passes(tmp_path):
    state_path = tmp_path / "run-state.json"
    state_path.write_text(json.dumps({
        "schema_version": 1,
        "identity": {"repository": "org/repo", "run_id": "1", "attempt": "1", "suite": "backend", "shard": "0", "build_reference": "abc"},
        "test_process": {"exit_code": 0, "exception": None},
        "report": {"valid": True, "tests": 1, "failures": 0, "errors": 0, "skipped": 1},
        "import": {"status": "passed", "exit_code": 0, "job_id": 7},
        "gate": {"status": "passed", "exit_code": 0, "passed": True},
    }), encoding="utf-8")
    summary_path = tmp_path / "summary.md"
    output_path = tmp_path / "outputs"
    output_path.write_text("", encoding="utf-8")

    assert ci_quality_loop.finalize(SimpleNamespace(
        state=str(state_path), summary_file=str(summary_path), run_url="", github_output=str(output_path),
    )) == 0

    assert "**Overall:** FAIL" in summary_path.read_text(encoding="utf-8")
    assert "final_status=failed" in output_path.read_text(encoding="utf-8")


def feedback_args(tmp_path, *, platform="github", repository="org/repo", run_id="41", attempt="2", sha="a" * 40):
    report_path = tmp_path / "junit.xml"
    report_path.write_text(
        '<testsuite tests="2" failures="0" errors="0" skipped="0">'
        '<testcase name="one"/><testcase name="two"/></testsuite>',
        encoding="utf-8",
    )
    identity = {
        "platform": platform,
        "repository": repository,
        "run_id": run_id,
        "attempt": attempt,
        "suite": "backend",
        "shard": "0",
        "external_run_id": ci_quality_loop.stable_external_run_id(
            repository, run_id, attempt, "backend", "0", platform,
        ),
        "build_reference": sha,
    }
    state_path = tmp_path / "run-state.json"
    state_path.write_text(json.dumps({
        "schema_version": 1,
        "identity": identity,
        "test_process": {"exit_code": 0, "exception": None, "timed_out": False},
        "report": {**ci_quality_loop.analyze_junit(report_path), "path": str(report_path), "error": None},
        "import": {"status": "not_run", "exit_code": None},
        "gate": {"status": "not_run", "exit_code": None},
    }), encoding="utf-8")
    return SimpleNamespace(
        enabled=True,
        platform=platform,
        state=str(state_path),
        report=str(report_path),
        repository=repository,
        sha=sha,
        run_id=run_id,
        attempt=attempt,
        suite="backend",
        shard="0",
        summary_file=str(tmp_path / "summary.md"),
        template=None,
    )


def test_pr_feedback_is_disabled_without_an_explicit_enable_flag(tmp_path):
    args = SimpleNamespace(enabled=False, summary_file=str(tmp_path / "summary.md"))

    assert ci_quality_loop.pr_feedback(args) == 0
    assert not Path(args.summary_file).exists()


def test_pr_feedback_accepts_exact_complete_offline_evidence_for_gitlab(tmp_path):
    args = feedback_args(
        tmp_path, platform="gitlab", repository="group/subgroup/project", run_id="99", attempt="801",
    )

    assert ci_quality_loop.pr_feedback(args) == 0
    summary = Path(args.summary_file).read_text(encoding="utf-8")
    assert "quality check: PASS" in summary
    assert "group/subgroup/project" in summary
    assert "gitlab:group/subgroup/project:run:99:attempt:801" in summary
    assert "not run in this isolated MR job" in summary


@pytest.mark.parametrize(("field", "value"), [
    ("repository", "fork/repo"),
    ("sha", "b" * 40),
    ("run_id", "42"),
    ("attempt", "3"),
])
def test_pr_feedback_fails_when_any_bound_identity_differs(tmp_path, field, value):
    args = feedback_args(tmp_path)
    setattr(args, field, value)

    assert ci_quality_loop.pr_feedback(args) == 1
    summary = Path(args.summary_file).read_text(encoding="utf-8")
    assert "quality check: FAIL" in summary
    assert "run_identity_mismatch" in summary


def test_pr_feedback_rejects_replaced_report_even_when_counts_match(tmp_path):
    args = feedback_args(tmp_path)
    report = Path(args.report)
    report.write_bytes(report.read_bytes().replace(b'name="one"', b'name="xxx"'))
    assert ci_quality_loop.pr_feedback(args) == 1
    assert 'junit_content_mismatch' in Path(args.summary_file).read_text(encoding='utf8')


def test_pr_feedback_fails_on_pytest_failure_and_preserves_failure_counts(tmp_path):
    args = feedback_args(tmp_path)
    state_path = Path(args.state)
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["test_process"]["exit_code"] = 1
    state["report"].update({"failures": 1, "failed": 1, "passed": 1})
    Path(args.report).write_text(
        '<testsuite tests="2" failures="1" errors="0" skipped="0">'
        '<testcase name="one"><failure/></testcase><testcase name="two"/></testsuite>',
        encoding="utf-8",
    )
    state_path.write_text(json.dumps(state), encoding="utf-8")

    assert ci_quality_loop.pr_feedback(args) == 1
    summary = Path(args.summary_file).read_text(encoding="utf-8")
    assert "test_process_failed" in summary
    assert "1 failed" in summary


def test_pr_feedback_rejects_unexpected_external_gate_evidence(tmp_path):
    args = feedback_args(tmp_path)
    state = json.loads(Path(args.state).read_text(encoding="utf-8"))
    state["gate"] = {"status": "passed", "passed": True}
    Path(args.state).write_text(json.dumps(state), encoding="utf-8")

    assert ci_quality_loop.pr_feedback(args) == 1
    assert "unexpected_external_gate_evidence" in Path(args.summary_file).read_text(encoding="utf-8")


def test_pr_feedback_rejects_template_paths_outside_the_ci_template_directory(tmp_path):
    args = feedback_args(tmp_path)
    args.template = "README.md"

    assert ci_quality_loop.pr_feedback(args) == 1
    summary = Path(args.summary_file).read_text(encoding="utf-8")
    assert "template_invalid" in summary
    assert "quality feedback: FAIL" in summary


def test_pr_feedback_allows_another_trusted_template_under_the_template_root(tmp_path):
    args = feedback_args(tmp_path)
    args.template = "scripts/ci-templates/github-pr-quality-feedback.md"

    assert ci_quality_loop.pr_feedback(args) == 0
    assert "quality check: PASS" in Path(args.summary_file).read_text(encoding="utf-8")


def test_pr_feedback_fails_for_skipped_or_missing_junit_evidence(tmp_path):
    args = feedback_args(tmp_path)
    report_path = Path(args.report)
    report_path.write_text(
        '<testsuite tests="1" failures="0" errors="0" skipped="1">'
        '<testcase name="not-run"><skipped/></testcase></testsuite>',
        encoding="utf-8",
    )
    state = json.loads(Path(args.state).read_text(encoding="utf-8"))
    state["report"].update(ci_quality_loop.analyze_junit(report_path))
    Path(args.state).write_text(json.dumps(state), encoding="utf-8")

    assert ci_quality_loop.pr_feedback(args) == 1
    summary = Path(args.summary_file).read_text(encoding="utf-8")
    assert "junit_missing_or_invalid" in summary
    assert "1 skipped" in summary

    args.state = str(tmp_path / "missing-state.json")
    args.report = str(tmp_path / "missing-report.xml")
    assert ci_quality_loop.pr_feedback(args) == 1
    assert "evidence_missing_or_invalid" in Path(args.summary_file).read_text(encoding="utf-8")
