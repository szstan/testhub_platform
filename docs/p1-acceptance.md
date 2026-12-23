# P1 产品能力验收表

对应 [全面改进清单](testhub-improvement-roadmap.md) 的 8 个 P1 子项。以下是未提交工作区的本地验证结果，不是生产签字。验收以真实关联和可复核证据为准，模型、设备、托管平台与真实服务均未在本轮调用。

## 使用入口与反例

| 子项 | 已实现与验证 | 限制及需要另验的内容 |
|---|---|---|
| 1 · 需求影响草稿 | [需求分析](AI_CASE_GENERATION.md) → 比较两份文档 → 保存审批草稿 → 另一名有写权限的成员填写理由批准/驳回。服务端重算并保存依据。[回归](../apps/requirement_analysis/tests/test_requirement_impact.py) | 文档变化、跨项目、自审及重复决定拒绝；审批只改变草稿状态，不自动修改资产或执行回归 |
| 2 · AI 用例生命周期 | 生成质量面板展示任务与采纳 TestCase 的稳定映射及修改、执行、缺陷关系、删除和移动。[回归](../apps/requirement_analysis/tests/test_case_adoption.py) | 未建映射的旧记录显示未知，移出原项目隐藏详情。缺陷关联不是因果证明，长期留存与风险增量仍需约定口径 |
| 3 · AI 失败分类与反馈 | [执行治理](unified-execution-governance.md) → 失败复核 → 规则聚类、模型建议、人工确认/纠正、审计和一致率。[回归](../apps/executions/tests/test_failure_intelligence.py) | 仅启用两个开关且存在授权 reviewer 模型时才可请求建议。失败分类拒绝客户端伪造，其他已有建议类型保留兼容入口。实际模型质量未评估 |
| 4 · 静态影响查询 | [Web UI](UI_AUTOMATION_WORKBENCH.md) → 元素列表 → 关联影响范围，查看同项目页面对象、步骤、脚本、用例和套件 | 限已保存的结构化引用；手写动态定位器、外部代码及 APP 组件不可由此推断 |
| 5 · 脚本修订与回滚 | 脚本列表 → 修订历史 → 选择目标版本并确认。回滚写新修订，旧界面版本冲突拒绝。[回归](../apps/ui_automation/tests/test_reuse_impact_and_script_revisions.py) | 不执行代码。列表不返回历史内容；快照存于数据库，备份应按脚本内容敏感级别保护 |
| 6 · 数据准备与回收 | [数据集与插件](unified-execution-governance.md) → 设置有效期 → 按运行 ID 登记准备对象 → 逐项核对并确认回收。[回归](../apps/executions/tests/test_dataset_lifecycle.py) | 过期拒绝新使用，保留执行快照；回收是操作员对外部已完成操作的确认，平台不自动删除外部资源 |
| 7 · 性能退化时间窗 | [性能报告](p1-performance-window.md) → 退化区间 → 查看对应的压力机采样和复制时间范围。[回归](../apps/perf_testing/tests/test_performance_window.py) | 仅比较同场景、环境指纹一致的不同已完成执行，缺证标为不可比。压力机指标不代表服务端指标，时间重合不是因果结论 |
| 8 · PR/MR 检查 | [接入手册](p1-pr-feedback.md) → GitHub 原生 job 摘要或 GitLab JUnit 报告；运行身份、退出码、文件路径、摘要和计数不一致时不放行。[回归](../scripts/tests/test_ci_quality_loop.py) | 默认关闭，无内网或平台写入权限；这不是正式发布门禁。需管理员复核 runner 隔离及受保护配置后试点 |

## 升级前检查

1. 确保上一阶段所有未提交文件随实现一起交付，包括 QI 的 CI 来源迁移。单独复制本次 UI 或脚本不足以运行。
2. 备份目标库，在独立测试环境先检查 `python manage.py migrate --plan`，确认包含新增的 [需求 0008](../apps/requirement_analysis/migrations/0008_impact_drafts_and_adoption_trace.py)、[执行 0021](../apps/executions/migrations/0021_executionfailurereviewaudit.py)、[执行 0022](../apps/executions/migrations/0022_dataset_fixture_lifecycle.py)、[Web UI 0010](../apps/ui_automation/migrations/0010_script_revision_history.py)。按 Django 依赖顺序演练升级与恢复，禁止把回退数据库迁移当成无损撤销。
3. 用项目成员、只读用户、独立审批者、非成员分别复核可见性。首次试点保持模型与外部写入关闭。确认无误后再按各模块文档启用，P0 和 P2 仍按独立验收条件推进。

## 复审修复 R1–R8

| 编号 | 保护与回归 |
|---|---|
| R1 | job、fixture、数据集转移/删除共用行锁；加锁后重新确认项目、授权、有效性。受控时序回归覆盖转移、禁用、过期、删除、撤权；[两条真实行锁测试](../apps/executions/tests/test_dataset_mysql_concurrency.py) 进入 MySQL 专项，SQLite 不算通过。 |
| R2 | 前端冻结脚本与历史行，关闭、切页、切换脚本后忽略旧响应；后端核对 `history_id`、脚本、项目、目标和当前版。**回滚接口新增必需 `history_id`，前后端必须配套升级**，旧请求不再接受。 |
| R3 | 项目、页面对象、元素、定位器影响与脚本请求按上下文隔离。覆盖 A 慢 B 快、失败重试、拒绝旧对象操作及有效对象操作。 |
| R4 | 独立审批人可查看该草稿保存的变更、关联、候选、建议、回归步骤。标题或正文过期时审批返回 409。 |
| R5 | 草稿按状态及稳定顺序分页；101 条数据可读第二页。 |
| R6 | fixture 可分页、按项目与状态筛选，回收确认固定到选择的对象引用。 |
| R7 | 页面对象选择器跨页取全，回归覆盖选择并关联第 21 个元素。 |
| R8 | 5001 个不同键的同签名聚类可以分页并复核单个键；整簇仍受 5000 限制。显式空键不再作为整簇请求。 |

[两项 CI 风险](p1-pr-feedback.md) 已增加基线策略、副本隔离、低权限子进程、环境白名单与保护状态检查。真实托管环境、分支策略和凭据隔离需要管理员另验；默认不开启。

## 本地门禁（复审修复后）

- 后端 `apps tests scripts/tests`：3630 通过，15 跳过，87 警告。跳过为 12 项数据库能力、1 项 APP 设备执行和 2 个仅在缺少 Locust 时适用的分支。
- 前端全量串行：844 通过，0 失败。lint、隔离生产模式构建通过，大于 500 kB 的分块提示仍在。4 份 YAML、40 个 shell 步骤语法检查通过。
- 模拟 GitHub 和 GitLab 两种身份运行 `pr-regression` 与 `pr-feedback`，各 92 项通过，核心反馈及必测项清单核验通过；不重复累加。不含容器降权及真实平台验收。
- 空白 SQLite 执行 167 项迁移并核对 195 个模型对应的表和字段；跳过四个 SQLite 不支持的表注释操作。Django check、模型无漂移、迁移计划为空。未验证真实 MySQL 锁和升级。
- 与复审前同环境生成的 OpenAPI 直接比较，未发现检查器能够识别的新增破坏性结构差异。历史契约基线仍有 2587 条差异输出，和上一阶段逐字节一致。Schema 生成器有 351 条错误（63 种）、1350 条警告（373 种）。结构对比不能识别全部运行约束，特别是新增的脚本回滚 `history_id` 校验。
- 未运行浏览器端到端、真实模型、外部清理、真实压测、远程 CI 或生产部署。
