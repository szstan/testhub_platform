# TestHub 第二轮全模块易用性与业务闭环审查（2026-12-19）

**结论：本地工程和已验证代表链路通过；生产结论仍为 NO-GO。** 本轮基于当前未提交源码执行，确认并修复15项新问题。

当前基线 `d3e9e223b62a8cf0d6dfb323527ed55eef99fea6`，tree `d715e90ce0ef316e2dbb52d495a00e6f1d777683`，源/测试清单 `1335` 文件，指纹 `122847fe5da8454a1f9480aa14556b44a5a40dd790917e33b0151329d3717a52`。此前提交 `6d75175` 的9项修复保持有效。

## 本轮修复

| ID | 级别 | 问题 | 当前状态 |
|---|---|---|---|
| UX2-001 | medium | 手工用例创建/编辑向用户提供不可写项目 | fixed_verified |
| UX2-002 | medium | 套件成员保存部分成功后无法在原地安全重试 | fixed_verified |
| UX2-003 | medium | 评审用例分页失败保留旧行且无重试状态 | fixed_verified |
| UX2-004 | high | 报告日期选择器导致各面板统计时间口径混杂 | fixed_verified |
| UX2-005 | medium | 报告项目筛选只加载第一页 | fixed_verified |
| UX2-006 | medium | 质量智能看板统计只计算前200条 | fixed_verified |
| UX2-007 | medium | 失败簇交接需要用户填写数据库ID | fixed_verified |
| UX2-008 | medium | API测试报告历史只能看到最新20次执行 | fixed_verified |
| UX2-009 | medium | UI脚本及相关管理页项目选择截断在第一页 | fixed_verified |
| UX2-010 | medium | APP用例项目/应用包选项截断且失败时仍可能进入执行 | fixed_verified |
| UX2-011 | medium | Judge知识库指标值只读取前200条 | fixed_verified |
| ROOT-UX2-001 | high | 版本延迟保存会写入新弹窗或关闭其未保存草稿 | fixed_verified |
| ROOT-UX2-002 | medium | AI采纳流程向只读用户提供不可写项目 | fixed_verified |
| RV2-001 | medium | 质量智能日期范围的结束日排除当天后续记录 | fixed_verified |
| RV2-002 | medium | 生成用例项目加载失败后采纳弹窗缺少恢复入口 | fixed_verified |

其中 ROOT-UX2-001 是实际浏览器和组件级延迟ACK复现的版本弹窗问题，ROOT-UX2-002 是只读角色的AI采纳项目选项问题。所有15项均有对应回归或实际隔离验证。最终OpenCodeReview检查48个可审查文件，返回16条技术意见；根因处置后剩余支持性问题为0。并发2的独立复核也已完成：后端10个实现模块无新问题，前端37个文件发现3个边界问题，均已修复并由最终门禁覆盖。

## 门禁与实际链路

- 后端：**3448 passed、12 skipped、87 warnings**。
- 前端：**787 passed、0 failed**；lint、生产构建、Django check、迁移计划和diff检查通过。
- 实际入口：96/96 页面入口通过。
- 实际串行浏览器业务：波次6/6、分页4/4、恢复6/6、AI采纳2/2。
- 实际链路：报告项目超过20个可选，质量智能201条统计，失败簇按名称映射/分配/关联，API旧执行第2页可达，UI第101个项目可选，APP第101个项目/包可选，KB第201条值可编辑保存。
- 实际失败恢复：资料/项目/版本保存失败后保留输入并重试；套件丢失ACK后原地重试；评审第2页503清空旧行后重试；报告导出失败后重试。
- 实际AI下游交接：明确标记的合成输出采纳到手工用例，再进入套件、计划、执行结果和报表；未调用模型provider。

## 20大模块覆盖

| 模块 | 本轮证据 | 结论边界 |
|---|---|---|
| users | controlled_contract | profile save failure retains draft and retry persists; auth success provider/external not retested. |
| projects | controlled_contract | project save failure retains draft and retry persists; role boundaries retained. |
| versions | real_local_with_delayed_response | save failure retry and delayed ACK dialog isolation verified. |
| testcases | real_local | readonly empty options and manual project options verified. |
| testsuites | controlled_contract | lost ACK membership retry converges; suite handoff remains from prior evidence. |
| reviews | controlled_contract | failed page2 selection clears and same-page retry loads. |
| defects | reused_prior_validated | previous complete local lifecycle and project options remain valid. |
| executions | reused_prior_validated | previous plan/run/result/permission evidence remains valid. |
| reports_quality | real_local | period consistency, full project options, QI counts, named failure-cluster handoff verified. |
| api_testing | real_local | old API execution page2 reachable; prior async execute/idempotency remains valid. |
| ui_automation | real_local | 101st UI project selectable in authoring screens; no engine executed. |
| app_automation | real_local | 101st APP project/package selectable; device actions blocked/not invoked. |
| perf_testing | reused_prior_validated | configuration/invalid-load/stop contracts; native load external_blocked. |
| requirement_analysis | real_local | synthetic output adopted into actual downstream manual chain; provider blocked. |
| assistant | reused_prior_validated | missing provider recovery and session isolation remain valid. |
| llm_judge | real_local | KB value page201 edit saved; real judging provider not invoked. |
| monitor_notifications | reused_prior_validated | owned probe/history and notification ownership previous evidence valid. |
| data_factory | reused_prior_validated | Redis history freshness/deletion semantics previous evidence valid. |
| configuration_docs_mcp | reused_prior_validated | configuration/catalog/approval and active-channel boundary previous evidence valid. |
| analytics_portal | reused_prior_validated | analytics persistence and portal entry previous evidence valid. |

## 生产上线阻塞条件

- **production_mysql**：MySQL row locks/concurrency/collation/JSON and production migration upgrade not exercised.
- **linux_native_execution**：Linux process-group/pidfd stop, native UI/Locust engine not exercised.
- **mobile_devices**：Physical/approved APP device, APK/session/lease actions not exercised.
- **providers_notifications_integrations**：Real AI/Dify/Judge, SMTP/SMS/webhook/Prometheus/external systems not called.
- **strict_release_delivery**：manifest-v2 clean archive, Linux wheelhouse, staging/readiness/strict pilot/rollback not performed.
- **tls_wss**：TLS certificate/DNS/443/WSS acceptance not performed.

第16步 `click_image` 点击“确定”仅在弹窗存在时执行的具体配置仍未定位，本轮没有对未知流程做猜测性修改。

## 证据

- [2026-12-19-prelaunch-ux-round2.json](2026-12-19-prelaunch-ux-round2.json)：本轮发现、处置、模块覆盖和发布边界。
- `2026-12-19-prelaunch-ux-round2-evidence.zip`：原始门禁、浏览器/API证据、回归测试、源指纹和技术审查材料。
本轮没有部署或推送。
