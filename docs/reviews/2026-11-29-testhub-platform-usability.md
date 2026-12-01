# TestHub 全模块上线前易用性与链路审查

**本轮结论：45 项确认缺陷已完成代码与定向回归闭环；本地受限链路验收通过。生产全流程放行仍有外部环境条件。**

覆盖 22 个后端领域与门户、文档中心两条横向链路，共 24 个审查单元；审查基于当前代码、隔离数据库和真实 Chromium 的 DOM、键盘、导航及 HTTP 状态。没有像素级视觉评定。

- 基准 HEAD：`a7c77250aec90380a7c95ef35150443baed22d52`。
- 最终产品源码：1320 个文件，SHA-256 `babc94daf04ee7dff3ef5b245eb59594e6bd916f460a0633836341abce58af34`。
- 保留原工作区、空暂存补丁和原有 `nul`；未提交、推送或部署。
- 使用可丢弃 SQLite、Redis、前端、Django 与本地 worker；未读取开发凭据，未发送真实通知，未进行外部压测。

## 验收结果

| 项目 | 结果 | 证据 |
|---|---|---|
| Analytics 开启的后端全量 | 3192 passed，12 skipped | `acceptance-backend.log` |
| Node 全量 | 682 passed，0 failed | `acceptance-node.log` |
| ESLint / 生产构建 | 均 exit 0 | `acceptance-lint.log` / `acceptance-build.log` |
| 当前源码稳定 | 四门禁运行前后源码、HEAD、暂存哈希一致 | `acceptance-gates.json` |
| 四角色页面入口 | 24 × owner/writer/viewer/admin = 96，全部通过；应用 pageerror / API 5xx 均 0 | `browser-after-root-roles.json` |
| 具体链路断言 | Root 40、AI/数据 33；均通过，含受控故障验证 | `runtime-matrix.json` 逐格证据 |
| 独立代码复核 | 原4组 + 修复后定向复核覆盖 131 个产品改动文件；所有结果已收取 | `independent-closure.json` |

最终独立复核新增的 APP 筛选和跨账号刷新，另有真实 Chromium 正反验证；测试使用临时 ORM 报告元数据，没有连接物理 APP。原40/33项观察保留原始来源，新增验收与差异证明见 `source-compatibility.json` 和 `browser-after-root-final-review-after.json`。最终性能停止竞态及测试断言修改只影响未作真实运行的性能执行器/后端测试；浏览器观测源码8599的13项变更已单独保留，最后差异再按文件哈希核对，没有改写浏览器原始来源。

最终入口串行验收为96/96、0应用错误/5xx。此前两个独立浏览器上下文的并行探针有一次 `POST /api/auth/token/refresh/` 返回500，后台为 `sqlite3.OperationalError: database is locked`，且一项入口失败；该次完整记录保留在 `browser-after-root-roles-final-review-concurrent-initial.json`，不计为通过。串行重跑通过不能替代实际MySQL与多客户端并发验收。

这些数量不是完整生产流程成功率。96 项只证明页面入口；40/33 项含局部动作、受控错误和前置阻断。12 个后端 skip 保留在原日志中，不计为通过。构建仍有已有的大包体积提示，测试仍有依赖/SQLite 等警告。

## 逐模块矩阵

**R** = 真实本地的明确子链路；**C** = 组件/数据库/模拟进程/受控拦截契约；**E** = 依赖外部条件未执行；**—** = 不适用。
**144 格分布为 R 91 / C 30 / E 18 / — 5，不能表述为 144 条完整流程通过。** 每格实际断言、角色、证据文件和范围备注在 [CSV 矩阵](2026-11-29-testhub-platform-usability-matrix.csv) 及 `runtime-matrix.json` 中。

| 模块 | 导航入口 | 前置/创建/编辑 | 执行/处理 | 结果/历史 | 失败/空态恢复 | 角色边界 | 已验证范围与限制 |
|---|---|---|---|---|---|---|---|
| 账号、登录与个人资料 | R | R | R | R | C | C | 本地资料校验/保存/刷新真实通过；身份隔离与更多会话异常由契约/DB 回归覆盖。 |
| 项目与团队 | R | R | R | R | C | R | 真实创建、编辑、添加 tester/viewer 成员；删除尾页恢复为组件回归，未在浏览器构造多页数据。 |
| 版本与发布关联 | R | R | R | R | C | R | 真实创建/编辑/重开及只读成员隐藏写控件；多页和异常恢复为组件契约。 |
| 配置、通知与共享能力 | R | R | E | R | R | R | 普通用户概览与管理员路由守卫真实通过；配置写入仅验证项目环境。未发送通知、测试 SMTP 或调用真实 provider。 |
| 行为分析与采集 | R | — | R | C | C | C | VITE 与 backend Analytics 开启，真实页面导航 POST201；无独立分析仪表盘，事件读写/隐私边界由 DB 契约覆盖。 |
| MCP 管理与待确认 | R | E | E | R | C | C | 真实目录、工具详情、待确认/日志空列表；未请求展示本人 API key 的接入配置接口，也未执行真实 MCP 客户端调用/审批链路。 |
| 手工测试用例 | R | R | R | R | C | R | 真实创建/编辑、评论、附件上传与下载、修订 API 和重开；服务异常/更多边界归入组件/DB 契约。 |
| 手工测试套件 | R | R | R | R | C | R | 真实创建套件、保留原用例 ID 并打开计划选择器；只读套件写操作禁用。更多空集合/失败边界为契约。 |
| 用例评审 | R | R | R | R | C | R | 真实创建评审、意见解决 PATCH200、writer 提交评审、viewer 只读；没有重开用户明确 defer 的 reused-route 候选。 |
| 缺陷管理 | R | R | R | R | R | R | 真实创建、项目同事选项、指派、writer 开始/提交修复、评论、viewer 只读和真实404恢复。列表批量目录的完整边界另由契约/DB验证。 |
| 测试执行与任务中心 | R | R | E | C | C | R | 手工计划描述创建/编辑/重开与 viewer/writer 权限真实通过；统一任务执行、重试 readiness 与失败复核主要为契约，未运行真实 CI/native worker 链路。 |
| 测试报告 | R | — | R | R | C | C | 真实手工统计 dashboard、CSV 下载和统一结果入口；CSV 不是原生统一执行报告。 |
| 质量智能分析 | R | E | E | R | C | C | 启用后的 dashboard/刷新/失败聚类空状态真实通过；没有真实来源运行摄取，不将空列表当成聚类/基线/隔离闭环。 |
| 接口测试与定时任务 | R | R | E | R | C | R | 真实环境变量创建、编辑与重开；HTTP/WS 远端执行及报告未跑，方法/JSON/调度兼容等边界为 focused/全量契约。 |
| UI 自动化与智能模式 | R | R | E | R | C | R | 真实拒绝受限 loopback 目标400并解释原因；在明确 ORM seed 的项目中创建用例、保存 wait250ms 步骤；运行被真实 readiness/网络策略阻断。未削弱产品网络策略，原生浏览器执行/报告仍待环境验证。 |
| APP 自动化 | R | R | E | R | C | R | 真实启用 Appium、保存/重开、设备依赖提示和 terminal 报告空列表。未连接物理设备；原生成员具有写能力，viewer 测的是 native outsider，不是全局只读。 |
| 需求分析与用例生成 | R | C | E | E | C | R | 真实进入工作区、项目选择与 readiness；缺配置时普通用户获管理员指引，管理员配置入口可达。503拦截后重试访问真实本地API；未保存 provider 配置、未提交生成任务、无新生成结果。 |
| AI 助手 | R | E | E | R | C | R | 真实读取隔离数据库的会话/消息与第二页历史，验证归属隔离；分页503为受控故障，重试成功。使用已清理的临时ORM历史；没有向Dify发送消息或创建持久新会话。 |
| LLM Judge | R | E | E | R | C | R | 真实进入单条评分与历史空态，验证 writer/admin 配置权限；JUDGE_MOCK为false，未调用真实评分/provider。503错误提示使用浏览器拦截，不计真实评分重试。 |
| 测试数据工厂 | R | R | R | R | C | R | 真实工具目录、配置表单、转换结果及历史输入输出匹配，viewer看不到writer的记录；首次503为受控拦截，随后真实本地重试成功。 |
| 性能测试 | R | R | E | E | C | R | 真实创建性能项目、可进入新场景编辑器；未执行 JMeter、加压、停止真实压测或采集 Prometheus。强停和终态恢复是 DB/mock-process/组件契约。 |
| 监控与告警 | R | R | E | R | R | C | 真实 JSON 校验、修正保存、重开值保真；目标保持 disabled，未进行探测或发告警。管理员未保存配置调试权限为契约。 |
| 门户、菜单与跨模块导航 | R | — | R | — | R | R | 真实 Enter/Space 打开新模块窗口、质量洞察入口、角色配置入口和四角色直接刷新；无门户创建或历史报表功能。 |
| 文档中心与帮助 | R | — | R | R | C | C | 真实文档读取、可用内部 Markdown 链接、空搜索与恢复；503 故障注入后清旧内容/真实重试为 controlled_contract。无文档编辑 UI。 |

## 修复清单

原审查去重后 39 项，加真实浏览器中新发现的 2 项、最终独立复核新增 4 项，共 45 个归并后的问题项。停止流程的后续竞态、身份绑定与已捕获子进程处置均归并在 UX-INDEPENDENT-001，均有独立处置记录，不重复计数；另补齐一处测试断言缺口。严重度沿用有证据的用户影响；表中“本地子链路”不表示复现了该缺陷的所有边界。源码/契约断言与真实浏览器证据分别保留。

| 编号 | 影响级别 | 修复问题 | 运行时证据等级 |
|---|---|---|---|
| UX-FND-001 | 中 | 版本操作与项目选择未按写权限限制 | 本地子链路（范围见矩阵） |
| UX-FND-002 | 中 | 普通用户配置入口进入管理员通知页且名称误导 | 本地子链路（范围见矩阵） |
| UX-FND-003 | 中 | MCP未启用时吞掉服务端可操作的配置错误 | 契约 / 部分本地观察 |
| UX-FND-004 | 中 | 文档加载失败或乱序会显示另一篇内容 | 契约 / 部分本地观察 |
| UX-FND-005 | 低 | 帮助文档相对Markdown链接进入错误页面或不存在目标 | 本地子链路（范围见矩阵） |
| UX-FND-006 | 低 | 项目/版本最后一页删除后保留已删除行 | 契约 / 部分本地观察 |
| UX-MAN-001 | 中 | 手工套件入口不可发现且缺少复用用例的执行衔接 | 本地子链路（范围见矩阵） |
| UX-MAN-002 | 中 | 只读项目成员看到无法完成的评审/模板写操作 | 契约 / 部分本地观察 |
| UX-MAN-003 | 中 | 评审意见缺少解决状态和解决操作 | 本地子链路（范围见矩阵） |
| UX-MAN-004 | 中 | 缺陷动作无状态/角色边界提示 | 本地子链路（范围见矩阵） |
| UX-MAN-005 | 中 | 测试计划版本不随关联项目约束而过滤/清空 | 契约 / 部分本地观察 |
| UX-MAN-006 | 中 | 缺陷加载失败显示空记录和可操作按钮 | 本地子链路（范围见矩阵） |
| API-UX-001 | 中 | 历史重试实际重跑当前保存定义而非记录输入 | 契约 / 部分本地观察 |
| API-UX-002 | 中 | WebSocket会话临时消息与持久历史入口预期不一致 | 契约 / 部分本地观察 |
| API-UX-003 | 中 | WebSocket可选为只支持HTTP的定时任务 | 契约 / 部分本地观察 |
| API-UX-004 | 中 | 坏JSON静默转为raw并保存/发送 | 契约 / 部分本地观察 |
| API-UX-005 | 中 | CONNECT/TRACE可选但API模型不接受 | 契约 / 部分本地观察 |
| API-UX-006 | 中 | 接口环境项目选择只读取前20条 | 契约 / 部分本地观察 |
| UX-EXE-001 | 中 | 手工统计报告与统一执行结果的范围/入口不清楚 | 本地子链路（范围见矩阵） |
| UX-EXE-002 | 中 | 执行器未配置仍提供注定失败的重试 | 契约 / 部分本地观察 |
| UX-EXE-004 | 低 | 失败复核跳转没有携带任务上下文 | 契约 / 部分本地观察 |
| UX-EXE-005 | 中 | 测试计划描述成功保存后被丢弃 | 本地子链路（范围见矩阵） |
| UX-PERF-001 | 中 | 强制停止后可能长期停在STOPPING占用活动状态 | 契约 / 部分本地观察 |
| UX-PERF-002 | 中 | 引擎失败但SLA未评估时显示成功提示 | 契约 / 部分本地观察 |
| UX-PERF-003 | 中 | 监控JSON直接保存丢失编辑值 | 本地子链路（范围见矩阵） |
| UX-AI-001 | 中 | 缺提示词的普通用户被引到admin-only配置页 | 本地子链路（范围见矩阵） |
| UX-AI-002 | 中 | 生成任务统计只算前100条且遗漏revising | 契约 / 部分本地观察 |
| UX-AI-003 | 中 | 助手只展示首20条会话且无更多入口 | 契约 / 部分本地观察 |
| UX-AI-004 | 中 | 助手会话列表错误被呈现为空历史 | 契约 / 部分本地观察 |
| UX-AI-005 | 中 | Judge详情读取不存在字段导致维度/理由缺失 | 契约 / 部分本地观察 |
| UX-AI-006 | 高 | Judge传输/解析失败生成中性成功评分 | 契约 / 部分本地观察 |
| UX-UI-001 | 中 | UI套件移除最后用例无法清空且替换非原子 | 契约 / 部分本地观察 |
| UX-APP-001 | 高 | APP项目界面无法开启已支持的Appium引擎 | 本地子链路（范围见矩阵） |
| UX-APP-002 | 中 | APP项目/包/设备加载失败看似空列表 | 契约 / 部分本地观察 |
| UX-APP-003 | 中 | APP套件提交后缺少执行进度衔接 | 契约 / 部分本地观察 |
| UX-APP-004 | 中 | APP报告默认状态筛选与接口契约不匹配 | 契约 / 部分本地观察 |
| UX-ROOT-001 | 中 | 首页模块卡片不能通过键盘激活 | 本地子链路（范围见矩阵） |
| UX-ROOT-002 | 中 | 已启用的质量洞察模块缺少门户入口 | 本地子链路（范围见矩阵） |
| UX-ROOT-003 | 中 | 并发打开模块窗口时会话刷新互相干扰 | 本地子链路（范围见矩阵） |
| UX-RUNTIME-001 | 中 | 普通项目负责人无法在缺陷链路选择项目同事作为处理人 | 本地子链路（范围见矩阵） |
| UX-RUNTIME-002 | 中 | 只读项目成员在测试计划页仍获得编辑/关闭/批量删除入口 | 本地子链路（范围见矩阵） |
| UX-INDEPENDENT-001 | 高 | 性能测试强停未确认负载生成器子进程树退出 | 契约 / 部分本地观察 |
| UX-INDEPENDENT-002 | 中 | Judge重复维度被当作独立分数参与聚合 | 契约 / 部分本地观察 |
| UX-INDEPENDENT-003 | 中 | APP报告通过/失败筛选误用生命周期字段漏查完成记录 | 本地子链路（范围见矩阵） |
| UX-INDEPENDENT-004 | 高 | 跨窗口切换账号后刷新令牌与本地用户身份不一致 | 本地子链路（范围见矩阵） |

本轮两个运行时新增问题已保留正反证据：缺陷处理人目录原来只有本人，现可选择同项目同事且后端限定可见范围；只读成员原来能看到测试计划编辑/关闭控件且实际写请求 403，现隐藏写控件，writer 编辑 PUT 200 仍通过。

独立复核发现及处置：

- `backend`：28 文件，2 条发现；Concerns: all 28 assigned files reviewed, no skips; high process descendant-stop and medium duplicate dimension validation findings. No production flow validation.（agent://c5239ad4-f914-439a-aa99-073ea4b19f8f）。
- `manual`：30 文件，1 条发现；30/30 assigned paths reviewed, zero skipped. One medium report-filter issue remains; tests were read, not run. No production/external validation.（agent://448886ca-8e95-4e02-8865-0bee7ce6defa）。
- `frontend`：35 文件，1 条发现；Concerns: 35/35 files reviewed, zero skipped. One high cross-window identity mismatch. Bounded static review, no production or external validation. Both user-deferred candidates excluded.（agent://54955b70-b12e-4d16-bfb8-be87e3c3b6ac）。
- `locales`：36 文件，0 条发现；Approved; 36/36 files reviewed, zero skips, hashes matched. EN/zh-cn keys/placeholders/usages and docs targets reviewed. Source review only, no production validation.（agent://41fbf071-047d-4f6e-86fb-0ce196ceb9b9）。
- `postfix`：13 文件，3 条发现；Concerns: 13/13 scope paths reviewed; two high stop races and one low missing-assertion gap remain. Judge, APP outcome/legacy and cross-account identity fixes otherwise match their summaries. No test reruns or production validation.（agent://566b7641-640b-4fd7-9652-4047ab17b0eb）。
- `racefix`：4 文件，1 条发现；4/4 exact paths reviewed; initial launch and late-child races and missing assertions resolved, but one high identity-fencing concern remains. Windows fail-closed behavior is a documented deployment limitation.（agent://a258c45d-0221-41c6-93d8-e6ed166e6737）。
- `finalclosure`：5 文件，1 条发现；5/5 exact files reviewed; one residual numeric-PGID signal TOCTOU concern remains. No tests rerun.（agent://62d00998-e5d6-47b5-a6f8-95b6a981be2b）。
- `kernel`：2 文件，1 条发现；Numeric PGID action TOCTOU resolved;2/2hashes reviewed, one known captured-child escalation concern remains. Unsupported platforms/live Linux unverified as stated.（agent://87b43909-a672-4f92-a31a-2aaeeb685d4a）。
- `escalation`：2 文件，0 条发现；Approved: known-descendant escalation concern closed. Captured pidfds receive force after leader exit/movement, killpg only0, finalization requires group absence plus every captured handle exited.2/2reviewed, no related regression; live Linux/container acceptance not run.（agent://48d0e2cc-f6af-4f6c-a8a3-83035535a03d）。
- `UX-INDEPENDENT-001`（6条复核发现）：PID launch, late-child and reused-number concerns are closed with Linux pidfds. Capture precedes original identity/session checks; TERM/KILL only uses accepted kernel handles, including known-child force escalation after owner exit. killpg only observes signal0. Both captured-handle exits and group absence are required; descriptors close. Latest exact source review approves closure. Windows/no permitted pidfd remains a deployment blocker; no live Linux shutdown pass claimed.
- `UX-INDEPENDENT-002`（1条复核发现）：Duplicate score/veto dimensions reject into retry/exhaustion. Before3failed, focused9passed, post-fix source reviewed; no provider call.
- `UX-INDEPENDENT-003`（1条复核发现）：Explicit outcomes cover completed and compatible legacy rows. DB4/Node4pass; native before missing passed row, after suite/case pass/fail show only requested outcomes on actual200 lists; temporary ORM data cleaned.
- `UX-INDEPENDENT-004`（1条复核发现）：Refresh rejects mismatched/missing identity before token installation and clears only local state. Focused18pass; native old owner rejects/clears while admin reload succeeds.
- `VALIDATION-001`（1条复核发现）：Response status/exact IDs restored. Old test falsely passed with filtering bypassed; strengthened test rejects mutant and real API4pass. Validation gap is separate from45 product items.

## 必须保留的限制与上线条件

1. **部署数据库与并发**：实际 MySQL 迁移/升级、权限、索引、时区、备份恢复、跨实例并发与 cookie 刷新仍须在部署拓扑验收。本地 SQLite/单机 Redis 不覆盖这些条件。跨窗口刷新依赖安全上下文中的 Web Locks；不支持时保留原每窗口 single-flight 行为。
2. **原生执行与质量链路**：真实 HTTP/WebSocket 目标、UI 浏览器引擎、CI 回调、质量数据摄取、统一任务执行/取消/重试及报告需要受权目标与实际运行。UI loopback 创建实际返回 400 是网络策略按预期拒绝；本轮仅在明确 seed 的隔离项目保存 wait250ms 用例，readiness 阻断真实运行。空聚类或空报告不是处理成功。
3. **物理 APP**：设备/Appium/安装包/截图/执行/取消与报告仍须物理设备验收。API/UI/APP/PERF 的原生成员具有写权限，本轮 canonical manual viewer 在这些模块是 outsider，不能称为已实现全局只读角色。
4. **外部 AI**：需求生成、Dify、Judge/知识库需要实际 provider 配置及成功/失败/取消/历史闭环；本轮未执行真实调用。AI 验证包含明确的 503 拦截、无凭据临时 ORM fixture，以及 14 个非本地 HTTP 请求被阻断。临时 AI fixture 已清理。
5. **性能与监控**：JMeter、授权负载目标、真实强停、Prometheus 指标、监控探测、告警通知均未外部验收。停止测试使用数据库和模拟 Linux pidfd，不能作为实际压测进程停止证明。实际 TERM/KILL 仅通过身份绑定的 `pidfd_send_signal`，数值 `killpg` 仅作 signal-0 观察。**当前 Windows、无 pidfd 能力/权限的平台明确没有安全停止路径：会返回失败并保持 STOPPING；不能在依赖安全停止的部署上放行负载执行。需完成 Linux 内核、容器 syscall 权限及真实进程清理验收，或另行补齐平台归属边界。** 工作进程已退出且组仍存在时也不会凭旧数字 PID 再发信号；需运维核实，未谎报停止。监控目标保持 disabled。
6. **MCP/通知/外部同步**：真实客户端鉴权、确认审批与执行结果、SMTP/短信等通知、外部用例同步仍未完成。没有把读取空目录或空日志作为真实集成成功。

## 明确未纳入本轮闭环的候选

- 用户上一轮明确跳过的 `Collectionless scheduled request-owner candidate`：未验证、未修复，不计入本轮闭环。
- 用户上一轮明确跳过的 `ReviewForm reused-route stale-save candidate`：未验证、未修复，不计入本轮闭环。
- `UX-UI-002` 细粒度步骤百分比属于未采纳需求。本轮保留实际状态、执行 ID、取消和历史，没有编造进度。

## 证据审计与复验

原收据保留其产生时的状态；其中“待浏览器/待合并翻译”等文字由最终 ledger、矩阵和全量日志更新结论，不修改原始记录。早期并行任务复用通用日志名：Judge 的 `before-backend.log`、`before-frontend.log` 和 `after-frontend-focused.log` 当前内容不再对应原收据，不能作为 Judge 原始证据。已从确切会话条目恢复后台 4 failed / 2 passed 反例摘要；Judge 前端早期 2 failed / 1 passed 仅有原收据记录，未声称恢复原始输出。Judge 前端单独 3/3、早期后台60项及包含新重复维度回归的最终全量门禁分别留证。纠正映射见 `fix-closure-evidence.json`。

浏览器探针初期因路径、标签、等待条件错误产生的失败保留在 initial/attempt 文件中；修正探针后通过，未当成产品缺陷。两个浏览器派工因 host compaction 恢复超时终止，Root 已接手 8 个单元；失败派工不计覆盖。原11个修复派工、4个最终复核修复派工及停止竞态补丁派工、3个浏览器派工、原4组独立审阅及五轮修复后定向审阅均已收取或终止，无遗留工作。

证据目录：`.workflow/scratch/20261129-test-P60-platform-usability-112620/`。关键文件：`fix-ledger.json`、`fix-closure-evidence.json`、`acceptance-gates.json`、`runtime-matrix.json`、`independent-closure.json`、`evidence-seal.json`。Seal 用于检测交付后的变化；校验器同时核对原始日志语义、源码、逐文件复核、矩阵绑定与未验证限制，不能仅凭 seal 或报告自证通过。

```bash
python -c "import os,pytest;os.environ['ANALYTICS_ENABLED']='true';raise SystemExit(pytest.main(['apps','-q','--tb=short']))"
node --test "frontend/tests/*.test.mjs"
npm --prefix frontend run lint
npm --prefix frontend run build
python .workflow/scratch/20261129-test-P60-platform-usability-112620/verify_launch_usability.py
python .workflow/scratch/20261129-test-P60-platform-usability-112620/verify_launch_usability.py --self-test
```

离线校验器还用坏证据注入检查缺模块、来源漂移、虚增运行级别、伪造通过、缺独立复核、篡改日志、遗漏保留候选等情况，结果写入 `verifier-self-tests.json`。运行态清理证据在 `runtime-cleanup.json`。Goal 的最终 verified 状态由工具重新执行五条验收命令后决定；源码验收通过不构成外部环境的生产放行。
