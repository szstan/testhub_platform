#!/usr/bin/env python3
"""Run MySQL 8 integration cases and fail on skipped or incomplete coverage."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Sequence

try:
    from .ci_quality_loop import ReportError, analyze_junit
except ImportError:
    from ci_quality_loop import ReportError, analyze_junit


MYSQL_TESTS = (
    "apps/api_testing/test_suite_mysql_concurrency.py::test_mysql_suite_move_blocks_concurrent_add_from_the_old_project",
    "apps/api_testing/test_review_api_cancel_boundaries.py::test_mysql_case_cancel_waits_for_committed_request_acceptance",
    "apps/api_testing/test_review_api_cancel_boundaries.py::test_mysql_suite_terminal_commit_blocks_claim_replacement_until_both_records_commit",
    "apps/executions/tests/test_plan_sync_concurrency.py::test_separate_writer_cannot_save_into_plan_removal",
    "apps/executions/tests/test_dataset_mysql_concurrency.py::test_registration_waits_for_real_dataset_row_lock",
    "apps/executions/tests/test_prelaunch_run_report_write_scope.py::test_report_creation_requires_write_and_project_transfer_requires_both_scopes",
    "apps/api_testing/test_suite_execution_access.py::test_background_suite_execution_requires_access_to_current_project",
    "apps/testcases/test_asset_atomicity.py::test_revision_sequence_serializes_concurrent_parent_updates",
    "apps/users/tests/test_phone_lock_normalization.py::test_mysql_collation_equal_phone_numbers_share_a_lock_and_cannot_race",
    "apps/users/tests/test_auth_api.py::test_mysql_phone_write_stripes_do_not_block_distinct_numbers",
    "apps/users/tests/test_auth_api.py::test_mysql_simultaneous_registrations_with_same_phone_allow_only_one",
    "apps/app_automation/tests/test_element_archival.py::AppElementArchivalTests::test_mysql_search_keeps_exact_json_tag_match",
    "apps/perf_testing/tests/test_script_delete_admission.py::test_missing_admission_row_is_recreated_inside_the_callers_transaction",
    "apps/quality_intelligence/tests/test_maintenance_queue.py::test_maintenance_queue_keeps_item_history_reads_batched_and_window_bounded",
    "apps/reports/tests/test_review_defect_aggregation.py::test_dashboard_aggregates_only_json_arrays_in_database_and_keeps_acl",
    "apps/monitor/tests/test_scheduled_checks.py::test_worker_persists_probe_and_releases_lease",
)


def mysql_preflight() -> int:
    try:
        import django

        django.setup()
        from django.db import connection

        connection.ensure_connection()
        version = connection.mysql_version if connection.vendor == "mysql" else None
    except Exception as exc:
        print(f"MySQL regression preflight failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    if connection.vendor != "mysql" or not version or version < (8, 0):
        print("MySQL regression preflight failed: a MySQL 8+ connection is required", file=sys.stderr)
        return 1
    print(f"MySQL regression preflight passed: vendor=mysql server={version[0]}.{version[1]}")
    return 0


def run_mysql_tests(report_path: Path) -> int:
    if mysql_preflight() != 0:
        return 1
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.unlink(missing_ok=True)
    command: Sequence[str] = (
        sys.executable,
        "-m",
        "pytest",
        "-q",
        *MYSQL_TESTS,
        f"--junitxml={report_path}",
    )
    try:
        completed = subprocess.run(command, cwd=Path(__file__).resolve().parents[1], check=False)
        pytest_exit_code = completed.returncode
    except OSError as exc:
        print(f"MySQL regression pytest process failed: {type(exc).__name__}", file=sys.stderr)
        return 1

    try:
        report = analyze_junit(report_path, reject_skips=True)
    except ReportError as exc:
        print(f"MySQL regression report rejected: {exc}", file=sys.stderr)
        return 1
    print(
        "MySQL regression coverage: "
        f"tests={report['tests']} failures={report['failures']} errors={report['errors']} skipped=0 "
        f"pytest_exit_code={pytest_exit_code}"
    )
    return 0 if pytest_exit_code == 0 else 1


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    return run_mysql_tests(args.report)


if __name__ == "__main__":
    raise SystemExit(main())
