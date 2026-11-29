# TestHub 上线前易用性与业务链路审查

审查日期：2026-11-29。审查、确认问题修复和本地可用条件下的验收已完成；**完整生产上线仍阻断**，须按下方 8 类条件完成适用的真实外部验收。

本轮覆盖 22 个生产模块、8 个独立审查组，关闭 65 项确认问题：初审 49 项、同类排查 10 项、真实验收新增 3 项、独立复核新增 3 项。这个计数含测试契约/夹具/覆盖问题，不将其全部称为生产缺陷。`core_tests` 是测试包，不作为生产模块计数。

所有结论以当前工作区为基线，保留用户原有未提交/暂存内容。未暂存、提交、推送、部署或发送真实外部通知。

## 验收证据与边界

| 项目 | 实际结果 | 证据 |
|---|---|---|
| 后端 | ANALYTICS_ENABLED=true；3067 项通过，12 项跳过 | [acceptance-backend.json](../../.workflow/scratch/20261129-review-odyssey-launch-readiness-023904/acceptance-backend.json) / [acceptance-backend.log](../../.workflow/scratch/20261129-review-odyssey-launch-readiness-023904/acceptance-backend.log) |
| 前端 | Node 577 项通过；lint/build exit 0 | [acceptance-node.json](../../.workflow/scratch/20261129-review-odyssey-launch-readiness-023904/acceptance-node.json) / [acceptance-lint.json](../../.workflow/scratch/20261129-review-odyssey-launch-readiness-023904/acceptance-lint.json) / [acceptance-build.json](../../.workflow/scratch/20261129-review-odyssey-launch-readiness-023904/acceptance-build.json) |
| 隔离实际迁移 | SQLite fresh 0→162；upgrade 158→162；189 个 managed model 列核对，208 表 1500 条旧行保留 | [acceptance-migrations-fresh.json](../../.workflow/scratch/20261129-review-odyssey-launch-readiness-023904/acceptance-migrations-fresh.json) / [acceptance-migrations-upgrade.json](../../.workflow/scratch/20261129-review-odyssey-launch-readiness-023904/acceptance-migrations-upgrade.json) |
| 真实 Chromium | 50 次路由访问，6 项真实交互；未见页面 JS 异常或全局水平溢出 | [acceptance-browser-navigation.json](../../.workflow/scratch/20261129-review-odyssey-launch-readiness-023904/acceptance-browser-navigation.json) / [acceptance-browser-mutations.json](../../.workflow/scratch/20261129-review-odyssey-launch-readiness-023904/acceptance-browser-mutations.json) |
| 真实模块入口补验 | 最新编译版本 27 项模块根入口/管理员角色跳转检查，含有/无尾斜线 | [independent-browser-module-entries.json](../../.workflow/scratch/20261129-review-odyssey-launch-readiness-023904/independent-browser-module-entries.json) |
| 真实手工业务 HTTP | 10 段流程：项目→用例→成员→套件→计划/运行→缺陷→结果历史/稀疏更新→范围 CSV→拒绝/关联复审 | [acceptance-http-manual.json](../../.workflow/scratch/20261129-review-odyssey-launch-readiness-023904/acceptance-http-manual.json) |
| 真实 API 执行/取消 | 本地 HTTP + Redis/Celery 完成 1/1；取消后第二请求未发 | [acceptance-http-native.json](../../.workflow/scratch/20261129-review-odyssey-launch-readiness-023904/acceptance-http-native.json) |
| 真实统一任务恢复 | create 201 后首次 dispatch 请求中断；刷新复用同一 job，只创建 1 次；真实后端返回 409/unsupported 并清 pending | [acceptance-task-center.json](../../.workflow/scratch/20261129-review-odyssey-launch-readiness-023904/acceptance-task-center.json) |
| 独立复核 | 原 8 组初审 + 最终证据审计/关键源码抽查，派工均已收齐；逐文件本轮审查与跳过范围显式记录 | [independent-review.json](../../.workflow/scratch/20261129-review-odyssey-launch-readiness-023904/independent-review.json) / [final-review-coverage.json](../../.workflow/scratch/20261129-review-odyssey-launch-readiness-023904/final-review-coverage.json) |

四个完整门禁逐文件记录运行前后 hash，并与当前源码比较。并发修改使早期记录失效的部分已真实重跑；旧 focused hash 作为历史证据保留，最终台账另绑当前 hash。验收阶段 `acceptance-summary.json` 的 independent_review_complete=false 是当时快照；最终状态由 readiness-summary.json 和 independent-review.json 给出。

后端最终源码 SHA256：`2219ecdd48fd804c74bf93c4c58715c383737dcd6801c0dc2387dd5638de7a00`。

前端最终源码 SHA256：`d8a7af8f773e8baad7e4c916b516585b5d3ab214511175b35001e9a1d250beff`。

上述本地自动化**不代表真实外部联调**。浏览器访问/只读 API 不证明每个写操作都完成端到端验收；仅表中单列的交互/HTTP 流程具备对应运行证据。任务中心 unsupported 是真实失败收据与恢复能力的验收，不能据此宣称已配置原生统一执行路由。

## 逐模块结论

所有模块生产结论均继承 EXT-DB。表中补列各模块特有的外部条件。每个模块的入口、源码链、审查维度、修复 ID、真实运行范围和原始证据见机器矩阵。

| 模块 | 本地结论与功能边界 | 特有待验条件 |
|---|---|---|
| `users` 账号与个人资料 | 真实 owner/admin/viewer 登录；认证与资料回归通过，短信、邮件和生产并发仍待验。 | EXT-DELIVERY |
| `projects` 项目与成员 | 真实创建项目、成员关联、只读角色拒绝；按项目权限选择资源。 | 仅全局 EXT-DB；外部执行依赖按使用能力继承 |
| `versions` 版本 | 项目选择改用权限范围内完整列表，消除第一页截断。 | 仅全局 EXT-DB；外部执行依赖按使用能力继承 |
| `core` 系统配置与通知 | 通知凭据只写；省略字段保留、显式清空和管理员入口一致。 | EXT-DELIVERY |
| `mcp` MCP 控制台 | 审批按钮服从后端 can_approve，发起人与独立管理员约束一致；外部 MCP 执行待验。 | EXT-SYNC-CI-MCP |
| `testcases` 手工用例与同步 | 实际编辑保存重载、附件/评论/历史接口、导入失败落终态、XLSX 边界与纯文本保真；外部仓库同步待验。 | EXT-SYNC-CI-MCP |
| `testsuites` 手工套件 | 真实用例关联；只读控件、项目过滤、分页回退和错误反馈回归通过。 | 仅全局 EXT-DB；外部执行依赖按使用能力继承 |
| `reviews` 用例评审 | 真实拒绝后关联新轮次，保留旧轮次历史；候选评审人、项目多选与评论用例约束贯通。 | 仅全局 EXT-DB；外部执行依赖按使用能力继承 |
| `executions` 计划、执行与统一任务 | 真实计划/运行/结果/缺陷链路；稀疏更新保留未提交字段。任务中心中断刷新复用同一 job，真实未配置路由返回 unsupported，不能据此宣称已支持原生统一派发。 | EXT-SYNC-CI-MCP |
| `reports` 测试报告 | 真实限定项目 CSV 下载；项目/日期范围、公式前缀转义及下载失败反馈回归通过。 | 仅全局 EXT-DB；外部执行依赖按使用能力继承 |
| `defects` 缺陷 | 真实同项目缺陷创建关联与历史保留；跨项目和只读权限拒绝有回归证据。 | 仅全局 EXT-DB；外部执行依赖按使用能力继承 |
| `api_testing` API 测试 | 本地真实 Redis/Celery 执行完成，取消阻止第二请求；编辑幂等恢复、分页、历史清理、curl 和 WebSocket 上下文回归通过，远端与真实 WebSocket 待验。 | EXT-DELIVERY, EXT-REMOTE-API-WS |
| `ui_automation` UI 自动化 | 补齐 Page Object 入口、队列执行时 ACL 复验；脚本明确仅编写/导出。原生引擎启动受隔离网络边界阻断，loopback 目标被产品策略拒绝。 | EXT-AI, EXT-UI, EXT-DELIVERY |
| `app_automation` APP 自动化 | 套件选择跨页完整收集；设备列表区分失败/空态并禁用不可执行动作；设备租约/统计回归通过，真实 Android/ADB/Airtest/OCR 未验。 | EXT-APP |
| `perf_testing` 性能测试 | 预检后显式确认才启动；上传 JMX 的单步调试明确不支持；终态回调补偿公平轮转。JMeter 缺失，未开展负载测试。 | EXT-PERF-MONITOR |
| `monitor` 监控 | 普通用户提示先保存再检查，未保存配置的调试仅管理员可用；真实采集、曲线和告警投递待验。 | EXT-PERF-MONITOR, EXT-DELIVERY |
| `requirement_analysis` 需求分析与 AI 生成 | 入口/API/任务契约与错误路径已审；AI 配置入口按管理员权限限制，实际模型分析/生成待验。 | EXT-AI |
| `assistant` AI 助手 | 真实点击发送走缺少 provider 的 400 反馈，失败消息保留和重试入口可用；会话切换迟到响应隔离，Dify 真实响应待验。 | EXT-AI |
| `llm_judge` LLM Judge | 修复单例评分未定义变量；知识库原子导出/缓存刷新、批量暂停后取消、进度重试和 XLSX 导出回归通过，真实模型评分语义待验。 | EXT-AI |
| `data_factory` 数据工厂 | 真实执行、保存与认证读取；图片认证 Blob、JSON 下载类型和历史查看/复用回归通过。 | 仅全局 EXT-DB；外部执行依赖按使用能力继承 |
| `quality_intelligence` 质量智能 | 子资源独立服务端分页和迟到响应隔离；证据链接/复制/过期引用反馈可用，真实外部执行器能力继承各自 gate。 | 仅全局 EXT-DB；外部执行依赖按使用能力继承 |
| `analytics` 行为分析 | ANALYTICS_ENABLED=true 完整回归；首方路由归属、敏感信息脱敏、分页归属回归通过，真实浏览器事件采集返回 201。 | 仅全局 EXT-DB；外部执行依赖按使用能力继承 |

完整矩阵：[final-module-matrix.json](../../.workflow/scratch/20261129-review-odyssey-launch-readiness-023904/final-module-matrix.json)。逐条需求审计：[requirement-audit.json](../../.workflow/scratch/20261129-review-odyssey-launch-readiness-023904/requirement-audit.json)。

## 外部上线阻断条件

这些条件均为 pending_external_verification，没有用 mock、单元测试或仅能渲染 TestHub 的 Chromium 代替真实目标验收。

| Gate | 阻断能力 | 解除条件 |
|---|---|---|
| EXT-DB | Production deployment | Production-equivalent MySQL8 connection and approved disposable schema; run fresh/upgrade migrations and role/concurrency journeys. SQLite proof does not cover MySQL DDL/locking. Four table-comment operations were waived only on fresh SQLite. |
| EXT-AI | Enabling provider-backed AI features | Approved real AI/Dify endpoints, model IDs, credentials and a bounded request budget; verify analysis/generation, provider errors/retry, LLM Judge semantics and Browser Use. |
| EXT-UI | Claiming native UI execution ready | An approved reachable target allowed by production UI egress policy and a deployment environment in which the engine DNS-pinned proxy/browser bootstrap is verified. |
| EXT-APP | APP execution release | Approved Android/ADB device,application package and Airtest/OCR/component prerequisites; verify lock/lease,actual device actions,cancel,Channels reconnect and artifact report. |
| EXT-PERF-MONITOR | Performance load and live monitoring release | JMeter binary,JMX/authorized target and explicit load window/budget; real Prometheus or approved monitoring targets and alert channels. |
| EXT-DELIVERY | External SMS,email,webhook and notification delivery | Approved SMTP/SMS/webhook destinations and credentials; authorized bounded delivery tests. |
| EXT-SYNC-CI-MCP | Repository/CI/MCP integrations and supported unified native dispatch | Configure and verify dispatcher routes and source adapters for every intended native source; demonstrate real dispatch/result/cancellation on an approved target. Approved repositories,CI sender/provider credentials,external MCP server and any required human tool approval are also required for their integrations. An unsupported terminal receipt does not satisfy supported-dispatch acceptance. |
| EXT-REMOTE-API-WS | Target-specific remote API/WebSocket acceptance | Approved real remote endpoints and authentication/data fixtures,including a real WebSocket target for browser lifecycle checks. |

SQLite fresh 迁移仅对 4 个 table-comment 操作作兼容豁免；这不覆盖 MySQL DDL/锁/并发。隔离环境曾出现 SQLite 并发登录锁，随后浏览器验收串行执行；MySQL 生产并发仍须实测。LLM Judge 多进程须共享配置的 JUDGE_KB_DIR 才能观察同一知识库版本。

UI 原生引擎的浏览器/代理 bootstrap 被隔离网络 guard 阻断，loopback 项目地址仍被产品出站策略拒绝；未绕过策略。实际 Chromium 对 TestHub 页面操作成功，与该原生引擎结果分别记录。APP 未接真实设备；JMeter 不在 PATH，未压测、未生成真实资源曲线；未发送真实 SMS/邮件/webhook。

展示检查仅覆盖 1440×1000 桌面视口。截图、DOM 可见性、交互和溢出证据已保留；视觉辅助模型不可用，因此没有独立像素级审美或普遍移动端适配通过的结论。

12 项跳过分布如下；9 项要求真实 MySQL 功能/锁/并发，1 项要求 APP 设备执行夹具；另外 2 项因本机已安装 Locust 而跳过“Locust 不可用”的负向分支。跳过不计为通过，也不表示已执行真实 Locust 压测。逐项原因来自132通过/12跳过的定向 -rs 补验。

| 测试文件 | 跳过数 | 实际原因 |
|---|---|---|
| `apps/app_automation/tests/test_element_archival.py` | 1 | MySQL JSON_CONTAINS integration check |
| `apps/perf_testing/tests/test_full_flow.py` | 1 | locust 已安装，跳过拦截用例 |
| `apps/api_testing/test_review_api_cancel_boundaries.py` | 2 | SQLite does not implement select_for_update row locks |
| `apps/api_testing/test_suite_mysql_concurrency.py` | 1 | SQLite does not implement select_for_update row locks |
| `apps/defects/test_security_regressions.py` | 1 | Database doesn't support feature(s): has_select_for_update |
| `apps/testcases/test_asset_atomicity.py` | 1 | Concurrent revision row-lock verification requires MySQL or PostgreSQL |
| `apps/users/tests/test_auth_api.py` | 2 | SQLite does not implement select_for_update row locks |
| `apps/users/tests/test_phone_lock_normalization.py` | 1 | MySQL collation weights are not used by SQLite |
| `apps/app_automation/tests/test_app_flow.py` | 1 | APP UI flow requires an explicitly provisioned device and execution fixture |
| `apps/perf_testing/tests/test_locust_engine.py` | 1 | locust 已安装，跳过 unavailable 路径 |

跳过原因与 SQLite 锁错误的原始行号：[independent-evidence-corrections.json](../../.workflow/scratch/20261129-review-odyssey-launch-readiness-023904/independent-evidence-corrections.json)；原始补验输出：[independent-skip-reasons.log](../../.workflow/scratch/20261129-review-odyssey-launch-readiness-023904/independent-skip-reasons.log)。

## 65 项修复闭环

下表是最终摘要；逐文件当前 hash、原 focused hash、修复与运行证据保存在 final-closure-ledger.json。原始49项的严重度为7 high /32 medium /10 low；类比项没有事后补造严重度。

| ID | 所属模块 | 最终修复 |
|---|---|---|
| LR-FND-001 | versions | Version project filters and association selectors now use the authenticated all-projects endpoint, so the UI is no longer limited to the first paginated page. |
| LR-FND-002 | core | Notification config reads now return safe metadata and configured flags only. PATCH merges bot metadata while preserving omitted URL/secret fields; non-empty replacements are validated, blank values preserve, and explicit null clears. The UI never hydrates raw credentials, offers explicit clear controls, and suppresses editor/API requests for non-admin users. |
| LR-FND-003 | mcp | MCP pending rows now include can_approve computed from the backend's privileged-operator and non-initiator rules. The console only renders Approve when that capability is true and otherwise displays the independent-administrator wait state; server authorization remains unchanged. |
| LR-MAN-001 | reviews | Review creation, template defaults, and the review-list reviewer filter now use GET /reviews/reviews/eligible-reviewers/ with the applicable project scope instead of /auth/users/. Template defaults are intersected with eligible users. Project-scoped eligible reviewer lookup returns active writable candidates for readable project scopes; assignment/template/review writes keep their original write checks. Invalid IDs and unreadable mixed scopes are rejected. |
| LR-MAN-002 | testcases, testsuites, reviews | Testcase list/detail/edit and suite list mutation actions follow project.can_write. The testcase edit route renders a read-only state for viewers; comment and attachment mutation handlers also fail closed when can_write is false. Review list edit/delete/submit actions and review detail edit/submit/comment actions now require can_write=true for every associated project; handlers also recheck write capability before mutation. Project can_write is derived with existing project ACLs in manual case/suite/review serializers; backend mutation checks are retained. |
| LR-MAN-003 | testcases | 最终策略：编辑、详情和 XLSX 保留纯文本原值及真实换行；字面 &lt;br&gt; 不自动转成换行。旧 focused 方案已被 LR-AN-EXP-002 的保真修复取代，未标记的历史表示不做猜测转换。 |
| LR-MAN-004 | testcases | Case detail loads paginated revisions/comments and attachments, renders readable history plus loading/error/empty states, supports authorized comment creation and multipart upload, and downloads files through the authenticated project-scoped endpoint using a sanitized blob filename. Project-scoped case comment and attachment list/upload/download endpoints are wired. Missing files are safe 404s; read-only and unrelated users cannot mutate or download private data. |
| LR-MAN-005 | reviews | Rejected reviews stay terminal. The creator can start a new linked round; the form copies the prior projects and cases, offers currently eligible reviewers, submits parent_review_id, and routes to the new round. Detail displays parent and follow-up links. Existing assignments are not changed. Persisted nullable PROTECT parent_review migration preserves rejected assignments and original evidence. Linked project/case scope cannot be rewritten; deleting a linked prior round gives a useful validation error instead of500. |
| LR-MAN-006 | reviews, testsuites | Preserved the current TestSuiteList implementation: search/project changes reset to page one, and a stale page 404 (including deleting the last row on a later page) retries page one. Suite write controls remain gated by project.can_write. Project/status/reviewer filter changes and page-size changes reset to page 1. Review submission resets to page 1, and delete clamps the page to the new last page. |
| LR-MAN-007 | testcases | Broker publication failure settles the import record as failed with completion time and a safe error, returns503 instead of leaving a phantom pending job. |
| LR-MAN-008 | reviews | Template project association is now a multi-select, edit hydration retains every associated project ID, and save submits the complete project list. Existing template backend accepts and preserves all project links; complete project-list PATCH is covered. |
| LR-MAN-009 | reviews | Case-specific comments require a selected testcase in the UI and submit it unconditionally after validation. Read-only users cannot open or submit comment actions. Case comments require a linked testcase. Resolution PATCH preserves legacy mutable fields and destination ACL validation rather than silently dropping forbidden fields. |
| LR-EXE-001 | executions | Task Center now loads accessible projects and every page of enabled source bindings scoped by project and runnable source type. The run form resolves the selected binding against the native source catalog, displays backend route readiness and the catalog's native API environment, submits create with the existing Idempotency-Key contract, persists the operation and created job ID in localStorage by request fingerprint, and resumes after an uncertain response. A resumed operation reads the timeline first and only redispatches while the job remains pending. Unsupported routes return the backend receipt explicitly; APP approval-required bindings cannot be submitted. Binding environment metadata is marked informational and is never shown as an execution override. Root completed the missing integration: scoped project-name search is applied server-side and exact source_id lookup uses existing typed source parsing/native ACL resolution. Task Center now calls getExecutionSourceCatalogItem and no longer fabricates a resolved source from a truncated page. |
| LR-EXE-002 | executions, api_testing | Source Bindings now chooses accessible execution projects and native source projects/sources from the catalog instead of requiring typed IDs. Native catalog selectors use the backend's name search, handle loading and stale responses, and preserve selected options during search. API environment state is read-only. Generic metadata has an explicit informational-only explanation and no environment override example. Truncated catalog results are identified without falsely claiming that no native environment exists. Native suite environment remains authoritative. Only safe id/name is projected; metadata is explicitly informational. Exact bound-source lookup works beyond the first catalog page and enforces the actor/native project boundary. |
| LR-EXE-003 | executions, defects | Sparse status PATCH preserves omitted actual_result/comments/defects. Explicit new defect links are normalized, bounded and restricted to the run project; history captures values. Legacy UI adds actual-result editing and humane project-scoped defect options/loading/error/retry, persisted history, strict can_write, sparse single/batch snapshots, duplicate guards and preservation of edits made during a pending save. Unchanged legacy invalid defect data is not silently overwritten. |
| LR-EXE-004 | executions | Preserved the existing edit-specific validator wiring: the create form uses newPlanRules and the edit form uses editPlanRules; each is built against its own current form model. Added a real ExecutionListView setup regression that loads an existing plan with the create model empty, validates the edit model, and confirms the update request. |
| LR-EXE-005 | reports | Connected the dashboard action to the existing blob API for GET /api/reports/reports/export/. It sends the selected project and date range, checks for a non-empty response, downloads the server CSV using its attachment filename, and revokes the object URL. The existing server endpoint enforces accessible-project filtering and a 1-366 day bound. Failed requests no longer produce a success message. Server CSV is bounded to 1-366 days, uses readable project scope plus explicit selected-project filtering, excludes undated/out-of-window executed results, escapes spreadsheet formula prefixes, and rejects malformed or unbounded filter IDs. Original defect aggregation optimization is retained. |
| LR-EXE-006 | executions | The open Task Center timeline is refreshed on the existing poll cycle alongside the job list and continues until final_status or status is terminal. Requests are abortable and sequence-fenced when the selected job changes or the drawer closes; polling stops for terminal evidence and after unmount. |
| LR-EXE-007 | executions, quality_intelligence | Added actionable links for credential-free HTTP(S) and safe scheme-less relative references in both evidence tables. Scheme-bearing non-HTTP references, protocol-relative URLs, credentials, and control/backslash input remain non-clickable; copy is available with a clear reference-only or expired explanation. Root replaced the unavailable Copy icon with installed DocumentCopy and verified the final component regression. Safe reference-only fallback remains explicit. |
| LR-AUTO-001 | ui_automation | The claimed case worker now reloads the active actor and current test case, requires the case to remain in the execution project and that project to remain accessible, and fails closed before invoking TestCaseViewSet.run. Authorization failures are persisted as terminal error results with failure_stage=authorization, finished_at, error_message, and lease cleanup. |
| LR-AUTO-002 | ui_automation | Script UI now states authoring/export-only and that saved or legacy suite-linked scripts are not executed. Drafts and saved scripts can be downloaded client-side with sanitized filenames and language extensions. The editor activity panel is no longer labeled as execution logs. No server-side script engine, dependency, API execution path, schema change, or deletion of TestSuite.scripts associations was introduced. |
| LR-AUTO-003 | ui_automation | Page Object 管理器已接入认证路由和导航；现有 API 根据 accessible_projects 限定项目读取与操作，入口和项目范围链路已核对。 |
| LR-AUTO-004 | app_automation | The APP suite picker now follows a bounded maximum of 100 pages of 100 cases, keeps the selected project filter on each fixed-route request, and validates pagination count, next shape, row identities, duplicate IDs, truncation, and changing page counts. It shows a retryable load error, distinguishes successful empty results, and disables saving while data is loading or incomplete. Editing normalizes object-valued project fields and project changes clear stale selections. |
| LR-AUTO-005 | app_automation | The APP case page now tracks roster loading, failure, and successful completion separately. A failed load renders an inline retry action; a successful empty load renders a distinct empty-state message. Device selection and single, batch, and dataset execution controls are disabled during loading, after failure, or when no devices are available; execution handlers also fail closed without showing the misleading select-device warning. |
| LR-PERF-001 | perf_testing | First click calls only preflight; preview estimates/warnings; no launch until explicit valid confirmation. Loading/failure and duplicate confirmation are guarded. |
| LR-PERF-002 | perf_testing | Uploaded-script single-step debug explicitly unavailable, with tooltip and handler guard. API resolves script_ref and rejects uploaded-script debug instead of validating a different generated scenario. |
| LR-PERF-003 | perf_testing, executions | Persist pending/delivered/orphaned state in existing trusted callback JSON. Query only undelivered unified records (including legacy state-less rows), order by prior attempt then creation/PK to rotate failures, acknowledge delivery only after fenced/idempotent ingest. No schema migration required. |
| LR-PERF-004 | monitor | Only staff/superuser can invoke unsaved debug. Ordinary users get save-then-check guidance; backend permission unchanged. |
| LR-API-001 | api_testing | Editor refreshes case detail for the authoritative server execution fingerprint before every submission, compares it with the loaded snapshot, sends it to the backend, and preserves scoped durable retry identity with late actor/route/draft fencing. Existing list fingerprint export and cancellation contracts are preserved. |
| LR-API-002 | api_testing | WebSocket connect applies selected environment substitutions and enabled query parameters, validates ws/wss/http/https URL semantics, and explicitly rejects unsupported custom browser handshake headers with UI guidance rather than silently ignoring authentication. |
| LR-API-003 | api_testing | JSON messages parse and serialize to valid JSON text; invalid JSON is rejected before send. Binary mode sends the selected Blob/File bytes with appropriate display metadata rather than stale text. |
| LR-API-004 | api_testing | Schedule form follows all pages for suites/requests/environments/users. Resources publish atomically after successful collection; failures are visible/retryable, partial lists are cleared, and submit is disabled until options are ready. |
| LR-API-005 | api_testing | Notification backend applies task-name search and calendar date range under existing project scope. Invalid calendar dates/reversed ranges return400; UI status values now match lower-case server enums. |
| LR-API-006 | api_testing | A bodyless curl import resets raw/form buffers and sets the saved request body to explicit none, preventing retained POST content from an earlier request. |
| LR-API-007 | api_testing | Clear History performs an authenticated access-scoped protocol-specific deletion of up to500 rows and returns deleted/remaining counts. UI confirms a frozen protocol, guards duplicates/unmounted confirmation, clears selection, refreshes the visible list, and distinguishes partial completion from success. |
| LR-QUAL-001 | data_factory | Fetch generated image bytes through shared authenticated Axios endpoint, never bearer credentials in URLs. Render/download a blob URL, revoke on replacement/close/unmount and discard late responses. Surface fetch failure. |
| LR-QUAL-002 | data_factory | CSV-to-JSON download uses .json/application-json without CSV BOM. Also repaired missing CSV/JSON conversion input mapping and tool-specific comma default, discovered while exercising the actual component. |
| LR-QUAL-003 | data_factory | Saved history has input/output detail, JSON download and explicit load-input action. Restoring input never executes a tool; handles alternate field names/flag arrays and unavailable legacy tool warning. |
| LR-QUAL-004 | quality_intelligence | Items/evidence/comparisons/failures each have visible totals and independent server pagination; route/page request generations fence late responses; recompute refreshes the paginated comparison collection. |
| LR-QUAL-005 | analytics | Attribute quality-intelligence routes to stable quality_intelligence analytics module. |
| LR-AI-001 | llm_judge | Authenticated scoring and KB writes use request.user directly behind existing authentication. Removed undefined AnonymousUser references without widening endpoint permissions. |
| LR-AI-002 | assistant | Assistant history loads and sends retain their originating session/generation. Late completion cannot pop or append messages in a different selected session. |
| LR-AI-003 | assistant | Persist prompts as pending, mark sent after provider acknowledgement, and persist failed status/safe delivery_error on failed response/timeout. API returns failed user_message for retryable same-session UI state. Session create also returns stable database ID. |
| LR-AI-004 | llm_judge | Knowledge export writes/fsyncs a temporary file then atomically replaces shared JSON. Readers invalidate process-local cache using resolved path/mtime_ns/size/inode version. All deployed processes must share the configured JUDGE_KB_DIR to observe one exported dataset. |
| LR-AI-005 | llm_judge | Batch cancellation settles a durable cancelled status, clears task/attempt lease fences, releases admission capacity and best-effort revokes after commit. Old worker attempts cannot overwrite cancelled history or persist late results; per-actor admission remains locked/count-scoped. |
| LR-AI-006 | llm_judge | Transient progress errors mark displayed progress stale and retry the same batch rather than silently stopping polling. Error/retry state is visible; session and component lifecycle fencing remain. |
| LR-AI-007 | llm_judge | History and batch results expose ownership-filtered bounded XLSX exports with current history filters; history pagination is not confused with export scope. String cells are emitted as strings to avoid spreadsheet formula execution. Existing export dependencies are reused. |
| LR-AI-008 | llm_judge | Eager/checkpoint regressions execute captured on_commit callbacks, preserving production commit-before-publish behavior rather than weakening dispatch/lease semantics. |
| LR-AI-009 | llm_judge | Broker reachability has an explicit isolated test boundary and existing admission fixtures patch it. Confirmed unreachable/publish-failure fallback tests execute after commit without probing an actual external broker/provider. |
| LR-AN-EXE-001 | executions | Actor id joins source/project fingerprint; legacy unscoped entries are not resumed. |
| LR-AN-EXE-002 | executions | Capture actor/session generation and component lifetime, check at asynchronous boundaries, invalidate UI on actor changes; list request sequencing prevents stale filter overwrite. |
| LR-AN-WS-001 | api_testing | Ignore duplicate CONNECTING actions; use markRaw socket identity and guard every callback. |
| LR-AN-WS-002 | api_testing | Match HTTP currentValue-or-initialValue fallback and exact placeholder keys. |
| LR-AN-WS-003 | api_testing | Disconnect on request/project/environment/URL/type identity change; detach callbacks and clear per-connection messages. |
| LR-AN-EXP-001 | testcases | Reject imported row cells above 32767 characters before testcase creation. When legacy failure details exceed the XLSX limit, cap the report cell and append an explicit '... [truncated]' marker. |
| LR-AN-EXP-002 | testcases | Export the stored plain-text values directly. Normal newline characters continue to serialize as multiline XLSX cell content. |
| LR-AN-EXP-003 | testcases | Add a small JSON Blob error-message parser and use it in both testcase import-related download consumers, retaining localized fallback text for empty or non-JSON responses. |
| LR-AN-QUAL-001 | analytics | frontend/src/utils/tracker.js now maps auth routes and the first-party module destinations to stable module IDs; the assistant route is matched before the broader ai-generation prefix. apps/analytics/admin.py adds display labels for the resulting module IDs. The analytics model and serializer use a free-form CharField (max_length=64), not fixed choices, so no schema or migration change was needed. |
| LR-AN-QUAL-002 | executions | frontend/src/views/executions/ExecutionDetailView.vue stores current page and page size by run ID. Table data, pagination controls, page changes, and serial numbers use the matching run's state. |
| LR-ACC-SYNC-001 | testcases | Treat only superseded/deleted fence failures as no-op when the conditional terminal update affects no row; current permission/configuration failures still fail visibly. |
| LR-ACC-AI-001 | assistant | Bind both send buttons with an explicit no-arg call and type-guard optional retry text. |
| LR-ACC-AI-002 | requirement_analysis, users | Use existing administrator route guard, hide the AI model menu for ordinary users, and route their Home configuration entry to their allowed scheduled tasks. |
| LR-IND-SYNC-001 | testcases | Added task-level replaced/deleted claim success-no-op assertions that preserve a newer claim, plus a current-claim fence error assertion that must still fail visibly. |
| LR-IND-CFG-002 | users, core, requirement_analysis, api_testing, ui_automation, app_automation, llm_judge, defects, monitor, perf_testing, quality_intelligence, mcp | Configuration root now targets absolute /configuration/scheduled-task for all authenticated roles. Eleven other module defaults use their intended absolute children. Actual vue-router tests verify both slash forms, query preservation and explicit AI-model admin authorization. |
| LR-IND-WS-003 | api_testing | The target watcher includes nested query parameters, headers and selected-environment variables, closes the obsolete connection and clears messages. Counterexamples cover changed values, enablement, environment variables and handshake headers. |

最终复核覆盖清单含 181 个 OCR reviewable 路径：23 个当前文件经本轮独立源码复核，158 个明确跳过本轮逐行复核。后者有原模块审查、修复记录或全量测试等各自证据，但不冒充当前逐行独立批准。OCR preview/rules 均为确定性本地读取；未调用外部 OCR LLM。

## 复验与交付

在仓库根目录执行以下五个门禁；第五个脚本校验原 index、当前源码、65项闭环、22模块、真实运行收据、独立复核、报告和8类阻断条件。它验证历史证据，没有把已升级运行库重新伪装成158起点。

```bash
python -c "import os,pytest;os.environ['ANALYTICS_ENABLED']='true';raise SystemExit(pytest.main(['apps','-q','--tb=short']))"
node --test "frontend/tests/*.test.mjs"
npm --prefix frontend run lint
npm --prefix frontend run build
python .workflow/scratch/20261129-review-odyssey-launch-readiness-023904/verify_readiness.py
```

原 HEAD `8813a822915d0d3f9d10e0364cfd9db519c887b1` 与原暂存迁移文件保持不变；暂存 full-index patch SHA256 `4adae608b8aeb1b2f87cef38e757106871ee02448d6bab47b81a21017c280e16`。其他同期工作、补充文档及既有 nul 未回滚。

机器结论：[readiness-summary.json](../../.workflow/scratch/20261129-review-odyssey-launch-readiness-023904/readiness-summary.json)；源码闭环：[final-closure-ledger.json](../../.workflow/scratch/20261129-review-odyssey-launch-readiness-023904/final-closure-ledger.json)；审计封存：[readiness-audit-seal.json](../../.workflow/scratch/20261129-review-odyssey-launch-readiness-023904/readiness-audit-seal.json)。

本次交付是审查修复与有条件的上线结论。全部能力的生产放行须在适用外部 gate 通过后单独决定，当前未授权发布。
