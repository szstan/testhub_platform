# TestHub 两项延期候选后续修复（2026-12-01）

此前保留的两项候选现已完成本地修复与回归：`Collectionless scheduled request-owner candidate` 和 `ReviewForm reused-route stale-save candidate`。本轮从干净的 `c756dc1c01269f9501187ac285d0669d7324bde4` 开始，仅修改 4 个后端代码/测试文件和 2 个前端代码/测试文件。

## 修复结果

**无集合请求的调度归属。** 增加共享请求授权检查，从数据库读取当前作者、集合和项目，拒绝使用过期作用域或他人的私有请求。创建、部分更新及闲置的 API 请求引用均会校验；立即运行在创建日志和入队前预检；旧任务及直接执行在私有参数解析前、发送接受前重验。无集合请求仍为作者专有，包括管理员；项目成员及管理员对项目内请求的原有合法执行路径保留。没有放宽出站网络策略。

新增 23 个隔离 API、运行时和 worker 回归，修复前为 15 failed / 8 passed，修复后全部通过。断言包括：旧任务失败时接受计数为零，不调用 transport，不创建请求历史；数据库作者或作用域在准备期间发生变化时，也会在发送前拒绝。

**评审表单路由复用。** 用编辑 ID、后续评审父 ID、模板查询共同标识表单会话；切换时同步使旧操作失效，重置并重新加载当前草稿。详情、项目、评审人、用例及模板请求分别检查会话和请求代次；旧响应不覆盖当前数据、权限、选择或 loading 状态。保存前捕获目标和深拷贝载荷，在异步校验前标记 pending，阻止重复提交；旧校验、保存成功/失败及 finally 不会影响新会话、导航或新保存。卸载会失效异步操作并取消排队搜索。

新增 18 个真实 SFC 回归，覆盖 A→B→A、编辑转创建、切换父评审/模板、迟到成功/失败、当前选择保留、重复保存、校验失败及卸载。新增与既有评审定向测试合计 36/36 通过。

## 验证

| 检查 | 结果 |
|---|---|
| Analytics 开启，后端、顶层及交付脚本全量 | 3375 passed，12 skipped，87 warnings |
| API 测试模块全量 | 244 passed，3 skipped，6 warnings |
| 前端 Node 全量 | 751 passed，0 failed，0 skipped |
| ESLint | exit 0 |
| Vite 生产构建 | exit 0 |
| Git 空白检查及本轮源码哈希 | 通过 |

所有 HTTP 执行反例使用隔离数据库与受控 transport，未发送真实 HTTP、通知或压测。SFC 测试使用真实 Vue 响应式与编译后的组件，但不替代浏览器端到端验收。12 个跳过项及既有依赖、收集和较大 chunk 提示原样保留，没有算作通过。

## 证据身份与复核范围

- 原始诊断在 `c756dc1` 上分别复现了 2 个后端失败和 2 个前端失败。两份有界诊断结果为 `agent://24bfebfb-9f60-42f7-b588-18d50ce0ed93`、`agent://06bcdcea-2e6f-4218-a0f1-038b7c5daa96`。
- 前端实施子任务因网关并发限额中断，只留下部分代码和原始反例日志。主流程接手并完成补丁、18 项正式回归和全部验证；中断派工不作为完成或批准证据。
- `frontend-partial-before.log` 的 15 failed / 3 passed 对应该中途补丁，不能当作原始源码基线；原始反例、半成品与最终门禁分别归档。
- 当前 6 个代码/测试路径已按 OCR 规则和当前差异完成主流程复核，无跳过、无未处置发现。独立诊断不冒充对最终补丁的独立批准。
- 两个证据包内的离线校验器要求非空 source manifest、source count、gate list 和 evidence file list，并有篡改/失败门禁负例；空证据包不能被报告为通过。
- 此前的 [工作区收口记录](2026-12-01-testhub-closeout.md) 及其 ZIP 保持历史身份。其源码校验器不能拿来声明本轮新源码通过；本轮另有新的快照和收据。

## 交付与复验

- [本轮验证收据](2026-12-01-testhub-deferred-fixes.json)。
- [本轮证据包](2026-12-01-testhub-deferred-fixes-evidence.zip)：6 个源码/测试快照、规范化哈希、原始日志、根因记录、当前复核记录及离线校验器。

在当前完整 checkout 中重新运行：

```powershell
$env:ANALYTICS_ENABLED = 'true'
python -m pytest apps tests scripts/tests -q --tb=short
node --test "frontend/tests/*.test.mjs"
npm --prefix frontend run lint
npm --prefix frontend run build
git diff --check
```

离线校验检查本轮 6 个变化文件及包内日志、源码和门禁记录，并拒绝空 manifest、空门禁和篡改源码；它不代替重新运行测试：

```powershell
python -m zipfile -e docs/reviews/2026-12-01-testhub-deferred-fixes-evidence.zip .workflow/scratch/verify-deferred
python .workflow/scratch/verify-deferred/verify_deferred.py --root . --bundle docs/reviews/2026-12-01-testhub-deferred-fixes-evidence.zip
```

本轮未推送或部署。真实 MySQL、Linux/native 执行器、设备、外部 AI、通知及其他外部集成沿用对应环境验收条件，未因这两项代码修复而宣告生产放行；此前 SQLite 空库迁移遇到的 MySQL `COMMENT` 兼容问题也未在本轮改动。
