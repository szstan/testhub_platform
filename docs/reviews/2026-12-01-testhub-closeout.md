# TestHub 工作区收口与验证记录（2026-12-01）

本批代码完成本地清理、回归修复和验证，按后端、前端、文档与证据三组组织本地提交。未推送或部署；本地门禁不构成生产环境放行。

基准提交：`a7c77250aec90380a7c95ef35150443baed22d52`。本轮验证覆盖的 149 个产品、测试及文档中心文件，按 UTF-8/LF 规范化后的源码指纹为 `d3a462ccc2cac83b164418d788eaf703f39a0f91f14e86ec71ce7a95f7bff63c`。逐文件原始与规范化 SHA-256 保存在证据包的 `source-manifest.json`，便于不同操作系统复验。

## 本轮补充修复

| 问题 | 修复与验证 |
|---|---|
| 执行关联正常创建返回 500 | `ExecutionRequirementLink`、`ExecutionDefectLink` 没有 `created_by` 字段，移除错误的保存参数，保留跨项目校验及写权限。原失败测试复现后通过。 |
| 资源迁移绕过只读权限 | 构建、执行配置、数据集、矩阵、重试策略、通知订阅、插件及四类关联在更新时同时检查原范围和新范围；全局插件仍要求管理员。新增 35 个真实隔离 API 回归，修复前 12 失败、23 通过，修复后加既有权限回归共 42 通过。 |
| APP 测试依赖运行目录 | 两份测试使用自身 `import.meta.url` 解析路径，从仓库根目录或 `frontend` 目录执行均可定位源文件。 |
| 套件预填覆盖计划草稿 | 以表单流程代次隔离详情和选项响应，手工新建、重置和卸载会使旧预填失效；保留正常套件转计划。 |
| 已失效处理人重新出现在指派框 | 明确区分目录返回 `selected: null` 和缺少元数据，前者清除失效选择，后者保留已知标签。重新打开指派框也不恢复被拒绝的人员。 |
| 缺陷表单卸载后仍提交目录结果 | 卸载时作废目录和详情请求；旧成功、失败及后续查询不能修改已离开的目录界面或发出错误提示。 |
| SSO 兑换遗漏共享 cookie 锁 | 路由通过用户 store 的 `redeemExchangeCode` 兑换，复用登录、刷新、退出使用的 Web Lock，并检查本地会话代次。覆盖跨窗口顺序及过期兑换。 |
| 性能终态 SLA 被过期响应覆盖 | 已确认终态后忽略非终态详情及迟到的轮询、WebSocket 更新，保留 SLA、错误、汇总及进度，避免将 SLA 失败显示成成功。 |
| 文档链接丢失章节锚点 | 在白名单内加载文档后定位渲染标题；支持同页、跨页、重复标题及 Unicode 锚点，旧响应不能滚动新文档。未放宽 HTML 清洗或文档路径白名单。 |

本轮新增 35 个后端回归和 15 个前端回归。前端两组新增反例在修复前分别为 6 失败/1 通过和 7 失败/10 通过；修复后相关定向测试分别为 37/37 和 46/46，通过结果与最终全量门禁分开留证。

## 最终本地门禁

| 检查 | 结果 | 包内原始日志 |
|---|---|---|
| `pytest apps tests scripts/tests`，Analytics 开启 | 3352 passed，12 skipped，87 warnings | `logs/final-backend.log` |
| 顶层和交付脚本复验 | 105 passed，2 warnings | `logs/final-scripts.log` |
| Node 全量 | 733 passed，0 failed，0 skipped | `logs/node-final.log` |
| ESLint | exit 0 | `logs/lint-final.log` |
| Vite 生产构建 | exit 0 | `logs/build-final.log` |
| Git 空白检查 | exit 0 | `logs/diff-check.log` |
| Django system check、真实迁移依赖图和 `migrate --plan` | 通过；在隔离内存数据库中检查，未迁移开发或生产库 | `logs/system-check-and-migration-plan.log` |
| 本批中英文键和占位符 | 104 个变化键均成对且占位符一致 | `locales.json` |
| 当前变更常见凭据格式检查 | 149 个源码文件，未发现匹配；未读取凭据存储 | `sensitive-content-scan.json` |

跳过项不计通过，warning 原样保留。构建仍有既有重复翻译键和较大 chunk 提示；本轮变化的翻译键没有新增缺失或占位符差异。

## 复核与证据归属

- 两组前端原始复核覆盖 74 个指定路径，提出的 6 条问题全部修复；复核后的 4 路径和 7 路径哈希已与最终源码核对。当前结果为 `agent://60587beb-82b2-4af4-b9e7-d21c71c91023`、`agent://61c0a0f1-f733-403e-9616-ae575445e1e4`。
- 本轮大范围后端独立任务被终止，其取消结果不算审查通过。主流程接手：34 个未变文件严格匹配既有逐文件复核的原始 SHA-256，另外 3 个文件按当前源码检查；新增的执行迁移权限改动另作有界复核。详细归属与结果见 `backend-coverage.json`、`permission-final-review.json` 和 `review-coverage.json`。
- 本地化及文档中心由主流程检查。原 125 个 OCR 可审查路径及新增前端回归均在覆盖记录中说明；规则解析使用确定性的 OCR CLI，未将失败的工具包装调用或取消的任务当作批准。
- `nul` 已确认是命令错误输出并删除。旧报告、CSV、ZIP 为有引用关系的审查交付物，保留并单独归档。两份 CSV 分别为 144、13 条数据行，无空记录；两份 ZIP CRC 正常。
- 11 月 29 日、30 日的报告和证据继续对应各自原始源码、HEAD 和限制。本轮提交不重新解释为旧验证器已在新 HEAD 上通过，也不更新旧包的历史身份。

## 环境边界与保留事项

额外的 SQLite 空库迁移探针遇到现有 MySQL 表注释迁移的 `COMMENT` 语法错误，明确记为受阻，未计为迁移成功，未为通过探针改写生产迁移。真实 MySQL 升级、并发和部署拓扑仍需在对应环境验证。

当前 Windows 上的测试不替代 Linux pidfd、容器权限和真实进程组停止验收。真实 UI/APP 设备、AI provider、HTTP/WebSocket 目标、JMeter/Locust、Prometheus、通知及 CI/MCP 集成沿用各自外部环境验收条件；本轮没有发送真实通知或运行外部压测。受控 SFC 回归不是浏览器端到端验收。

此前明确延后的 `Collectionless scheduled request-owner candidate` 和 `ReviewForm reused-route stale-save candidate` 保持延后，未计入本轮已修复项。

## 交付与复验

- [本轮验证收据](2026-12-01-testhub-closeout.json)。
- [本轮证据包](2026-12-01-testhub-closeout-evidence.zip)：当前源码快照、哈希清单、原始门禁日志、修复前后反例、复核记录及严格非空证据校验器。
- 保留 [11 月 29 日历史报告](2026-11-29-testhub-platform-usability.md) 和 [11 月 30 日历史报告](2026-11-30-testhub-review-all-fixes.md)。

在完整当前 checkout 中运行：

```powershell
$env:ANALYTICS_ENABLED = 'true'
python -m pytest apps tests scripts/tests -q --tb=short
node --test "frontend/tests/*.test.mjs"
npm --prefix frontend run lint
npm --prefix frontend run build
git diff --check
```

证据包离线校验会检查 checkout 的规范化源码、包内源码、日志哈希、门禁结果、非空 manifest/evidence lists 及生产放行边界。它不代替重新运行测试：

```powershell
python -m zipfile -e docs/reviews/2026-12-01-testhub-closeout-evidence.zip .workflow/scratch/verify-closeout
python .workflow/scratch/verify-closeout/verify_closeout.py --root . --bundle docs/reviews/2026-12-01-testhub-closeout-evidence.zip
```
