## TestHub PR quality check: {{status}}

| 项目 | 结果 |
| --- | --- |
| Repository | {{repository}} |
| Commit SHA | `{{sha}}` |
| Run / attempt | {{run_id}} / {{attempt}} |
| Suite / shard | {{suite}} / {{shard}} |
| Local tests | {{tests}} total; {{passed}} passed; {{failed}} failed; {{errors}} errors; {{skipped}} skipped |
| External run ID | `{{external_run_id}}` |
| Evidence validation | `{{reason}}` |

TestHub import and release gate are not run in this isolated PR job. The native check reflects only the local test process and its complete JUnit report.
