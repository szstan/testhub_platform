## TestHub MR quality check: {{status}}

| 项目 | 结果 |
| --- | --- |
| Project path | {{repository}} |
| Pipeline commit SHA | `{{sha}}` |
| Pipeline / job attempt | {{run_id}} / {{attempt}} |
| Suite / shard | {{suite}} / {{shard}} |
| Local tests | {{tests}} total; {{passed}} passed; {{failed}} failed; {{errors}} errors; {{skipped}} skipped |
| External run ID | `{{external_run_id}}` |
| Evidence validation | `{{reason}}` |

GitLab receives the JUnit report as a native merge request test report. TestHub import and release gate are not run in this isolated MR job; the job status reflects only the local test process and its complete JUnit report.
