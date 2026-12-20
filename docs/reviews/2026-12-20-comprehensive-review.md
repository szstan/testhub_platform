# TestHub 双并发全模块审查（2026-12-20）

**本轮8项确认缺陷已修复，注明范围的本地工程门禁通过；生产放行结论仍为 NO-GO。** 两位审查代理最多并发2、无嵌套，分别复核当前后端与前端20个大模块的代表路径。此前仅检查改动文件的结论没有被当作全产品穷举。

基线 `0da50ad77c701dc98af93afdbec60b0ae35820e5`，基线tree `f157bc4ed03a2b199ca471d08856746e61d47bf9`；本轮源/测试指纹覆盖1342文件，聚合SHA256 `94bfea82f27ccd157ad9a76f5a30a3a7afee63f0c12283fbb2013d4190382c4a`。全部时间以原始JSON UTC为准。

## 发现及处置

| ID | 级别 | 确认问题 | 修复后的行为 |
|---|---|---|---|
| COMPREHENSIVE-BE-001 | high | Plan edits could cascade-delete recorded case results and audit history | Reject an edit that removes audited/legacy-result cases or runs with reports, within the existing atomic plan transaction. Keep metadata edits and removal of unexecuted cases allowed. Creating a new plan is the explicit alternative. |
| COMPREHENSIVE-BE-002 | high | Revoked APP project authors retained project case access and execution admission | Creator-only access now applies only to personal project-null cases; project-bound cases require current project membership, ownership or administration. Four execution actions are checked before device admission/queue. |
| COMPREHENSIVE-BE-003 | medium | Knowledge-base metric values accepted cross-KB relations | Validate effective supplied and retained company, period and metric references on create and partial update. Permit a valid atomic move of all three references. |
| COMPREHENSIVE-BE-004 | medium | Malformed performance execution-history limits returned server errors | Validate positive bounded integer input and return400 for malformed/nonpositive/overlong limits, preserving the100row cap and deterministic chronological ordering. No load engine started. |
| COMP-FE-001 | high | A delayed APP case list could overwrite the newly selected project's rows | Capture exact actor/project/search/page/size and request generation. Ignore obsolete success/error/finally, clear invalid selections and accept only visible current rows. Expose a current-filter error/retry. |
| ROOT-COMP-001 | medium | APP rendered controls referenced a deleted contextOptionsBlocked binding | Remove obsolete template references, preserving optional project/package catalogs and required device/lease/session checks. Add actual template rendering coverage. |
| ROOT-COMP-002 | medium | FailureClusters assigned history errors without displaying them, showing false empty state | Render an independent persistent history error/retry, distinguish failed data from genuine empty results and preserve independent project directory recovery. |
| ROOT-COMP-003 | medium | Invalid calendar/timestamp/overflow quality filters returned500 | Normalize invalid date parsers/overflow to field-specific400, keep same-day inclusive calendar bounds and exact timestamp semantics, and normalize naive datetimes in the current timezone. |

计划历史的处置是拒绝隐式删除已有结果的编辑，并原子回滚；没有引入假存档或抹掉旧记录。仍可修改元数据或移除从未执行的用例；业务需要新范围时可创建新计划。APP权限撤销不影响独立个人用例、当前成员、负责人或管理员。

## 当前验证与证据性质

- 后端全量：**3505 passed、12 skipped、87 warnings**。运行使用独立测试库、空配置repository和本轮自有Redis，不读取开发者.env。
- 前端Node全量：**794 passed、0 failed**。lint、前端构建和diff检查通过。
- 本轮新增后端57个回归全部通过，覆盖历史保护、成员撤销、同KB关系、history limit与质量日期；这些已计入全量。前端新增7个回归包含实际模板渲染和逆序响应，已计入Node全量。
- 实际隔离HTTP 5/5：拒绝删除历史的计划编辑且元数据仍可改；APP成员撤销/个人例外/重新入组；跨KB写入拒绝；history limit校验；非法日期400。未调用设备、队列或负载执行。
- Chromium受控链路3/3：簇列表503有错误/重试并区分真空态；APP目录失败重试和设备门槛；真实A/B请求逆序到达后仍保留B的行和选择。没有像素视觉评估。
- 当前四角色入口96/96通过，仅证明导航/DOM/API入口，不等于96个完整业务验收。
- Django check无错误、makemigrations --check无变化、migrate --plan无操作；独立库实际162迁移、189模型表/列核对，SQLite不支持的4个表注释操作仅在初始化临时跳过，production_mysql_accepted=false。
- 两位代理的最后修复差异复查均无剩余支持性发现；只建立静态closure，不能代替上述机械或真实局部验证。

## 20大模块覆盖

表中为两位代理声明并可定位的代表样本。20/20是审查单元覆盖率，不是源码行/端点/功能分支100%覆盖。精确路径清单见同名JSON的reviewers.coverage。

| 单元 | 后端样本 | 前端样本 | 范围与限制 |
|---|---|---|---|
| 认证、用户和资料 | apps/users/views.py, apps/users/serializers.py | frontend/src/views/profile/UserProfile.vue, frontend/src/stores/user.js | 登录/刷新/资料/密码和用户可见范围 |
| 项目和成员 | apps/projects/views.py, apps/projects/project_list_views.py | frontend/src/views/projects/ProjectList.vue | 项目CRUD、成员撤销、环境与可写能力 |
| 版本 | apps/versions/views.py, apps/versions/serializers.py | frontend/src/views/versions/VersionList.vue | 版本关联、可写范围、保存/删除和请求代际 |
| 手工用例 | apps/testcases/views.py, apps/testcases/serializers.py | frontend/src/views/testcases/TestCaseForm.vue, frontend/src/views/testcases/TestCaseEdit.vue | 创建编辑、项目选项、修订、附件和同步入口；未逐一执行所有导入导出 |
| 手工套件 | apps/testsuites/views.py, apps/testsuites/serializers.py | frontend/src/views/testsuites/TestSuiteList.vue | 套件CRUD、成员同项目、原子替换/排序和计划交接 |
| 评审 | apps/reviews/views.py, apps/reviews/serializers.py | frontend/src/views/reviews/ReviewForm.vue, frontend/src/views/reviews/ReviewList.vue | 评审项目/人员选择、分页恢复、评论和决策 |
| 缺陷 | apps/defects/views.py, apps/defects/serializers.py | frontend/src/views/defects/DefectForm.vue, frontend/src/views/defects/DefectList.vue | 权限、目标范围、状态流转、附件和列表 |
| 计划和统一执行 | apps/executions/views.py, apps/executions/models.py | frontend/src/views/executions/TaskCenter.vue, frontend/src/views/executions/SourceBindings.vue | 计划同步与历史保留、统一执行准入/状态/结果/重试代表路径；不把旧开发中组件当作全部活动计划页 |
| 报告和质量智能 | apps/reports/views.py, apps/reports/serializers.py | frontend/src/views/reports/AiTestReport.vue, frontend/src/views/quality-intelligence/QualityDashboard.vue | 时间窗口、摄取、治理、簇交接、错误/空态及参数校验 |
| API测试 | apps/api_testing/views.py, apps/api_testing/case_views.py | frontend/src/views/api-testing/ApiTestCaseEditor.vue, frontend/src/views/api-testing/ReportView.vue | 请求/用例/合同/套件执行、幂等、历史和计划任务 |
| UI自动化 | apps/ui_automation/views.py, apps/ui_automation/access.py | frontend/src/views/ui-automation/test-cases/TestCaseManager.vue, frontend/src/views/ui-automation/suites/SuiteList.vue | 工作台提交/重放/中止、项目范围、编辑和结果交接；未运行真实引擎 |
| APP自动化 | apps/app_automation/access.py, apps/app_automation/views/test_case_views.py | frontend/src/views/app-automation/test-cases/TestCaseList.vue, frontend/src/views/app-automation/reports/ReportList.vue | 列表竞态、成员撤销、设备/数据集/批次准入与历史；仅合成元数据，无实体设备动作 |
| 性能测试 | apps/perf_testing/views.py, apps/perf_testing/serializers.py | frontend/src/views/performance-testing/ScenarioEditor.vue | 场景配置、预检、派发/停止及历史参数；未发起负载 |
| 需求分析和生成采纳 | apps/requirement_analysis/views.py, apps/requirement_analysis/permissions.py | frontend/src/views/requirement-analysis/GeneratedTestCaseList.vue, frontend/src/views/requirement-analysis/TaskDetail.vue | 文档/项目权限、生成任务和采纳消费者；真实模型外部阻塞 |
| 智能助手 | apps/assistant/views.py | frontend/src/views/assistant/AssistantView.vue | 会话、消息所有权、投递和历史入口 |
| Judge、标准和知识库 | apps/llm_judge/views.py, apps/llm_judge/serializers.py | frontend/src/views/llm-judge/SingleJudge.vue, frontend/src/views/llm-judge/KnowledgeBase.vue | 单条/批次/标准、知识库关联完整性、导出和lookup恢复 |
| 监控和通知 | apps/monitor/views.py, apps/monitor/access.py | frontend/src/views/monitor/MonitorTargets.vue, frontend/src/views/monitor/NotificationChannels.vue | 目标/渠道配置、归属、探测/告警读取；未真实发送通知 |
| 数据工厂 | apps/data_factory/views.py, apps/data_factory/serializers.py | frontend/src/views/data-factory/DataFactory.vue | 输入、工具派发、保存和历史代表路径；非逐个工具穷举 |
| 配置、文档和MCP | apps/core/views.py, apps/core/docs_views.py | frontend/src/views/configuration/ConfigurationCenter.vue, frontend/src/views/configuration/ConfigurationOverview.vue | 配置权限、文档读取、MCP目录/审计/审批；配置子页非逐页穷举 |
| 埋点和门户 | apps/analytics/views.py, apps/analytics/serializers.py | frontend/src/views/Home.vue, frontend/src/router/index.js | 事件输入/限流和门户/路由样本；没有独立全量行为分析验收 |

## 仍需目标环境验收

- **production_mysql**：MySQL并发、行锁、JSON/collation与正式升级没有在本轮验收。SQLite162迁移/189表列检查不能替代。
- **linux_native_execution**：Linux进程组/pidfd停止及UI/性能原生引擎的真实执行与终止仍需目标环境。
- **mobile_devices**：实体或批准的仿真设备、APK/session、设备租约与动作清理未运行。
- **providers_and_integrations**：真实模型、Dify/Judge、SMTP/SMS/webhook、Prometheus和外部系统端到端未调用。
- **strict_release_delivery**：clean-checkout manifest-v2发布包、Linux wheelhouse、CI/staging/readiness/strict pilot/rollback证据仍未闭合。
- **tls_wss**：本地HTTP检查不替代DNS、证书、443与WSS验收。

统一执行路由仍需逐source的真实worker、回写、重试、中止和清理canary；本轮未启用真实route。正式发布按 `docs/release-delivery-checklist.md`，不能用本地SQLite和metadata验证替代。此前APP第16步click_image“确定”的具体流程仍未定位，因此没有猜测修改。

## 收尾与可复核材料

- [2026-12-20-comprehensive-review.json](2026-12-20-comprehensive-review.json)：8项发现处置、代理声明、覆盖边界、最新门禁、源指纹和清理回执。
- [2026-12-20-comprehensive-review-evidence.zip](2026-12-20-comprehensive-review-evidence.zip)：源manifest、前后反例、全量日志、实际局部HTTP/浏览器记录、复核规则及offline verifier。
- 本轮3个自建服务进程树已停止，65193/65194/65195端口关闭；未启动worker，也未停止预存服务。
- 原始前后日志保留：最初combined backend有3条未稳定fixture时间的排序断言，已修正fixture而未计作新产品缺陷；随后全量仅一条旧secret-fence期待400，现按更早的资源不可见404拒绝，已明确更新且保存记录不变。
- 修复、回归和证据合并为一个本地提交；本轮没有自动推送或部署。源指纹在提交后再次核对，具体SHA以Git中的包含提交为准，不伪造包含自身文档的commitSHA。
