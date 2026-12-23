# Quality Intelligence Rollout Runbook

This runbook introduces the derived quality-intelligence layer without changing source execution semantics. API, UI, APP, and performance applications remain the system of record.

## Release Sequence

1. Deploy the application code with `QUALITY_INTELLIGENCE_ENABLED=false`, `QUALITY_AI_ENABLED=false`, and `VITE_QUALITY_INTELLIGENCE_ENABLED=false` unless the environment explicitly enables the read-only feature. The backend and frontend flags must be enabled together.
2. Run the normal health checks:

   ```bash
   python manage.py check
   python manage.py makemigrations quality_intelligence --check --dry-run
   pytest -q apps/quality_intelligence/tests
   pytest -q apps/perf_testing/tests/test_comparison_report.py apps/perf_testing/tests/test_targets_eval.py
   npm --prefix frontend run lint
   npm --prefix frontend run build
   ```

3. Apply the quality migration during the normal database migration window. Do not run a quality migration against a database whose source-app migrations are not current.
4. Discover a bounded backfill with no writes:

   ```bash
   python manage.py ingest_quality --source API --project-id <project-id> --since <iso-start> --until <iso-end> --limit 100 --dry-run
   ```

5. Run the same bounded selection without `--dry-run`. Repeat execution is expected to reuse an unchanged quality run rather than create duplicate children.
6. Enable the read-only UI/API feature after a smoke check of `/quality-intelligence/dashboard`, `/quality-intelligence/runs`, `/quality-intelligence/failures`, `/quality-intelligence/profiles`, and `/quality-intelligence/baselines`.
7. Expand source and date ranges in separate batches. Preserve command output and failure counts for the release record.

## CI Result Projection

The existing CI flow remains the ingress path: `scripts/testhub_ci.py import-results` imports JUnit XML or Allure JSON into a unified execution job. After that transaction commits, the same job is projected through the quality-intelligence ingestion service when `QUALITY_INTELLIGENCE_ENABLED=true`. No additional CI endpoint or duplicate job is created.

- Use the existing `import-results` command with `--project-id`, `--format junit|allure`, a stable `--external-run-id`, and `--build-reference`. JUnit case properties such as `external_ref` / `automation_key` / `testcase_id` / `test_id` and Allure `testCaseId` provide stable case identity; existing class/name and history identifiers remain the fallback.
- CI projections use `source_type=CI`, `source_scope=CASE`, and `project_type=PROJECT`. Reads and writes resolve the global project namespace through the normal owner/member role checks. A same-numbered API/UI/APP/PERF project cannot grant access to a CI row.
- Replays reuse the unified job and its CI projection. An identical report does not add QI runs, items, failures, or evidence. Reusing the same external run ID with changed report bytes remains an import error.
- Failed and blocked test cases remain failed/error QI items and receive deterministic failure classification. Safe evidence contains a redacted per-case summary and a reference to the imported artifact record; raw report contents, local paths, and secrets are not copied into QI evidence.
- If QI projection fails, a `FAILED` QI run with `ci_projection_failed` and the error class is retained when the QI database is available. The original execution import remains committed. Existing successful QI projections are not overwritten by a later projection error.
- Malformed, empty, or otherwise rejected reports remain failures at the existing result-import boundary and do not create an execution job or QI run.

Enable backend projection with `QUALITY_INTELLIGENCE_ENABLED=true`. Enable the QI screens and source filters with `VITE_QUALITY_INTELLIGENCE_ENABLED=true` as well. `QUALITY_AI_ENABLED` is independent and is not required for CI ingestion. CI runs appear under the `CI job (JUnit/Allure)` source filter; they are ingested automatically with the existing CI import.

## Offline Maintenance Queue and Cluster Evidence

The read-only maintenance projection is available at `GET /api/quality-intelligence/maintenance/?days=7|30|90`. It returns a paginated profile queue (default page size 50, maximum 200), with source/project/environment identity, period attempt counts and stability status for each 7/30/90-day window, consecutive failing runs, failure and success timestamps, retry recovery, latest review state, evidence availability, owner, defect, and actionable signal codes. All counts are computed from quality rows visible to the caller. The selected `days` value controls stale/maintenance signals; the response keeps all three rolling windows for comparison.

- Event time uses run finish time, then start time, then the QI run creation time. Database aggregates compute each rolling window and retry-recovered-run counts across up to 90 days; per-profile recent attempt detail is capped at 100 items for reliability and consecutive-run calculations. A profile configured with a larger reliability window reports `sample_limited=true`.
- Consecutive failures count the latest attempt outcome per run and require at least three adjacent failing runs. Retry recovery counts runs with a failed attempt followed by a later passing attempt in that same run.
- Locator failures require the persisted locator rule/subtype. Missing assertions are signaled only when an API item explicitly stores `assertions_present=false`. Duration regression requires an existing regressed comparison whose metric key contains duration, time, or latency. Potential duplicate scenarios require the same active signature across multiple test keys and are labeled as candidates.
- Product or performance failures with an open cluster are linked to the existing human-managed owner/defect workflow. Pending review reflects the latest failure review record. Existing human correction and audit history remain visible; this endpoint does not write classifications, assignments, defects, quarantines, or release decisions.
- Unknown impact scope, version scope, and assertion state remain `UNKNOWN`; this layer does not infer shared page/component impact or version from an asset label where the source projection has no canonical field. Evidence without a row is reported as missing from QI, not as proof that the source system has none.

`GET /api/quality-intelligence/failure-clusters/<id>/history/` provides paginated failures with their QI run, test item, safe evidence projection, and human review audit. It is scoped through the same visible cluster/project access checks. Evidence uses the existing redacted `QualityEvidenceSerializer`; expired/unavailable or redacted states are surfaced rather than fetched from source storage. Each failure returns at most 20 newest evidence rows and 10 newest review audit rows; truncation flags indicate when more records exist.

## Backfill Controls

`ingest_quality` supports `--source`, repeated `--id`/`--ids`, `--project-id`, `--since`, `--until`, `--limit`, `--dry-run`, `--force`, and `--strict-missing`.

- Use `--dry-run` for discovery and normalization checks. It does not write `QualityRun` or child rows.
- Do not use `--force` for routine retries. It deletes and rebuilds derived children for an existing quality run.
- Use `--strict-missing` when missing source records must be reported as batch failures instead of retaining a `SOURCE_MISSING` projection.
- A failed source is isolated from other IDs in the same batch. Re-run only the failed IDs after correcting the source or environment issue.
- Never pass credentials, tokens, response bodies, local paths, or raw stack dumps as command arguments.

## Rollback

The quality layer is derived and can be disabled independently:

1. Disable `QUALITY_INTELLIGENCE_ENABLED`, `QUALITY_AI_ENABLED`, and `VITE_QUALITY_INTELLIGENCE_ENABLED` through the normal deployment configuration so both API and UI are hidden.
2. Stop any running `ingest_quality` process. Existing source runners, reports, and source APIs remain usable.
3. Preserve the quality tables for investigation unless removal is explicitly approved. To remove only derived projections, use a reviewed data-management operation rather than editing source executions.
4. To roll back the schema after all quality consumers are disabled, take a database backup and run the standard Django migration rollback for this app:

   ```bash
   python manage.py migrate quality_intelligence zero
   ```

   Verify that source-app migrations and tables are unchanged. Re-apply the quality migration before restoring the feature.

5. If the migration rollback cannot be performed in the target environment, leave the feature disabled. Do not modify source tables to compensate.

## Privacy and Access Checks

- Quality rows are readable only when the caller can access the source project as owner or member; unauthorized object details are returned as `404`.
- Public payloads are bounded and redacted. Evidence paths, secrets, raw stack traces, and source payloads must not be added to UI copy, logs, or incident tickets.
- Quarantine and flaky state are read by unified dispatch governance. An active approved quarantine blocks dispatch unless a privileged actor supplies an audited override reason; raw source results remain retained.
- Baseline comparisons and quality-gate evaluations are deterministic. A configured gate fails closed on missing/invalid data and preserves the raw attempt plus an immutable final snapshot.

## Verification and Known Limitation

Use SQLite test settings for local automated tests. The default local MySQL migration consistency check requires valid local database credentials; an `Access denied for user 'root'@'localhost'` warning means the database check was not executed, not that a migration diff was generated. Run the same migration check in the deployment environment with its normal credentials before release.

CI profile webhooks, automatic retry outbox, quarantine governance, and audited AI suggestions are implemented behind their feature and permission boundaries. AI remains disabled by default; suggestions are redacted, deterministic, reviewable, and never auto-applied.
