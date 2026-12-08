# TestHub 全模块上线前业务链路审查（2026-12-08）

本地工程门禁与下述代表链路通过；**生产放行结论：NO-GO，仍缺外部环境及正式交付证据。** 本次检查覆盖20个主要单元、入口/配置/处理/历史/恢复/角色6个方面，共120格；填写分类不表示120格均已做真实端到端验收。

基线 `bbc18535387bea39442367298ed5ad4359db085a`，分支 `fix/windows-pytest-stdio`。当前源码/测试清单共1348个文件，聚合SHA256 `ba8d0897f4e332e2e25eb854687d0da73625f24b2ec16979210ccd05975b5478`，完整manifest在证据包。实际执行时间以JSON UTC时间为准，scratch目录日期只是稳定目录名。

全过程仅1个审查代理、并发1、无嵌套；主流程负责复现、修复、验证。已保留两份既有报告元数据更正。使用独立SQLite/Redis/媒体和合成账户；未读取开发者.env/凭据，未使用真实业务数据、外部provider、设备或真实通知。

## 已修复问题

| ID | 级别 | 问题 | 修复与验证 |
|---|---|---|---|
| RV-001 | high | 只读成员可修改/删除旧执行任务并级联删除历史 | 原项目写入守卫；PATCH/PUT/DELETE与合法写者正例。 |
| RV-002 | high | 只读成员可写报告或将报告移到自己的项目 | 源/目标项目写权限，删除守卫，合法报告写入。 |
| RV-003 | medium | 缺陷项目选择遗漏第二页且可选只读项目 | 完整选项接口、can_write筛选、离开页面后的延迟响应丢弃。 |
| RV-004 | medium | 明确的队列失败导致第一次重试复用旧失败记录 | 匹配actor/project/case的持久FAILED终态释放key；不确定状态保留key。 |
| RV-005 | critical | MCP审批预览被广播到普通用户私人通知渠道 | 仅有效管理员/超级管理员拥有的启用渠道；sender捕获验证，无真实消息。 |
| RV-006 | high | 只读成员可修改质量治理或创建缺陷 | 统一对象写权限、源/映射/目标范围、保留独立管理员审批及EXECUTION项目命名空间。 |
| ROOT-001 | medium | 数据工厂历史在生成/编辑/删除后仍为旧缓存 | 按用户旋转cache namespace，使用公共cache API，覆盖Redis/LocMem。 |
| ROOT-002 | medium | 数据工厂不存在/越权删除及非法页被改写为500 | 保留DRF404错误语义。 |
| ROOT-003 | medium | 质量簇关联外部缺陷触发safe_reference未定义 | 导入既有安全引用helper，写者/管理员正例均通过。 |

所有9项均有根因修复及回归。前后证据包括run/report的7个拒绝场景、数据工厂5个反例，以及最后两处安全问题的36个案例（修复前18失败/18通过，修复后全部通过）。构造测试夹具时的脚本错误不计作产品缺陷；最初存在并发SQLite写入与请求契约修正，最终真实链路均串行重跑。

## 当前验证

- 后端：**3435 passed、12 skipped、87 warnings**；不是历史基线3381。
- 前端Node：**763 passed、0 failed**；lint、生产build、diff-check通过。最终后端修复没有改变前端gate对应源码。
- Django check无错误，makemigrations --check无变化，migrate --plan无操作；隔离库实际应用162个迁移并核对189个模型表/列。SQLite不支持的4个表注释操作仅在隔离初始化跳过，不构成MySQL验收。
- 12个skip：9个MySQL/真实行锁/排序权重/JSON条件，1个真实APP fixture未配置，2个因Locust已安装而不适用的missing-engine分支。132个通过的skip细节复核不叠加计入全量总数。
- 保留原始87条后端warning及Vite locales chunk>500kB提示；未通过降低门槛掩盖。

## 实际本地链路

- 96个Chromium入口检查：owner/writer/viewer/admin各24页；观察DOM、导航和API，没有像素视觉评估。
- 9条手工API流程：资料保存、项目/角色、版本、用例/评论/附件、套件、评审意见/决议、缺陷完整流转、计划分配/结果、报告。
- 10条服务流程：API请求与结果、UI/APP/性能配置、文档上传、助手/评分器缺配置响应、监控探测历史、Redis数据工厂历史、配置/MCP目录。UI/APP/性能配置保存不算原生执行成功。
- 浏览器5条业务操作：项目创建/刷新、用例评论/刷新、缺陷创建/刷新、只读控件、一次受控503后重试。4条是实际业务/角色检查，1条故障响应是注入。
- 实际HTTP套件执行后摄取到质量智能，重复摄取复用，跨项目隔离；报告CSV包含已保存结果。真实Redis/Celery单任务1/1步骤通过、终态/幂等/历史检查通过。
- 实际HTTP质量治理：只读成员被拒绝，写者可操作，本人审批409、独立管理员审批200。其源失败记录明确为合成夹具，未冒充真实外部失败。MCP通知接收者验证捕获sender，没有发送真实通知。

## 模块证据矩阵

`R=real_local`；`C=controlled_contract`（依赖模拟/当前平台条件）；`T=code_trace`；`E=external_blocked`；`N=not_applicable`。每格的范围和具体证据见同名JSON；T/E不计作运行成功，入口R不外推为完整业务成功。

| 模块 | 入口 | 创建/配置 | 处理/执行 | 结果/历史 | 故障/恢复 | 角色/上下文 |
|---|---|---|---|---|---|---|
| 认证/用户 | R | R | R | R | T | C |
| 项目/成员 | R | R | R | R | T | C |
| 版本 | R | R | N | R | T | C |
| 手工用例 | R | R | R | R | C | C |
| 手工套件 | R | R | R | R | T | C |
| 用例评审 | R | R | R | R | T | C |
| 缺陷 | R | R | R | R | T | C |
| 计划/执行中心 | R | R | R | R | T | C |
| 报告/质量智能 | R | R | R | R | T | R |
| API 测试 | R | R | R | R | C | C |
| UI 自动化 | R | R | E | C | C | C |
| APP 自动化 | R | R | E | C | C | C |
| 性能测试 | R | R | E | C | C | C |
| 需求分析/生成 | R | R | E | T | C | C |
| 智能助手 | R | R | E | C | R | C |
| LLM Judge/知识库 | R | R | E | C | R | C |
| 监控/通知 | R | R | R | R | T | C |
| 数据工厂 | R | R | R | R | R | C |
| 配置/文档/MCP | R | R | C | T | C | C |
| 埋点/门户 | R | N | R | R | C | C |

分类计数：code_trace=11、controlled_contract=33、external_blocked=6、not_applicable=2、real_local=68。

## 生产放行仍缺的证据

- **production_mysql**：MySQL并发/行锁/collation/JSON及正式升级未验收；SQLite162迁移通过不替代MySQL。
- **linux_native_engines_and_stop**：Linux pidfd/process-group停止、UI engine/Locust真实生成与终止需独立环境。
- **mobile_devices**：真实APP设备、批准APK/session、设备租约/动作/清理未运行。
- **providers_and_integrations**：真实AI/Dify/Judge、SMTP/SMS/webhook、Prometheus及外部系统端到端未运行。
- **strict_release_delivery**：clean-checkout manifest-v2 archive、Linux wheelhouse、CI/staging/readiness/strict pilot与rollback证据尚未在本轮生成/验收。
- **tls_wss**：DNS/证书/443窗口未验证；本地HTTP/WS不算TLS/WSS交付。

统一执行路由需要逐source的真实worker、回写、retry/cancel/cleanup canary；当前沙箱未配置路由，不因本地native API成功而宣称统一route上线完成。正式流程依据 `docs/release-delivery-checklist.md`。本轮没有部署或推送。

此前“第16步click_image 确定，仅弹窗存在时执行”的具体跟踪流程未定位，因此未修改该步骤；此项单独保留，不能写成已交付。

## 证据与收尾

- [2026-12-08-prelaunch-journeys.json](2026-12-08-prelaunch-journeys.json)：120格范围、发现处置、源指纹、门禁、跳过和外部门槛。
- [2026-12-08-prelaunch-journeys-evidence.zip](2026-12-08-prelaunch-journeys-evidence.zip)：可移植原始日志、局部反例、本地浏览器/API记录、隔离运行脚本、源manifest、审查规则与closure。
- 所有本轮拥有的Redis/backend/worker/frontend这4个进程树已停止，3个自有监听端口关闭；未停止预存服务。
- 验证后的修复、测试、审查报告与既有元数据更正合并本地提交；commit SHA以Git中的包含提交为准，报告不伪造自引用SHA。
