# TestHub 复核报告：13 项修复与验证

**本轮 13 项完成针对性修复、验证和有界独立复核；真实环境上线门槛仍保留。**

HEAD：`a7c77250aec90380a7c95ef35150443baed22d52`；暂存补丁 SHA：`e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`。本轮开始前源码：`babc94daf04ee7dff3ef5b245eb59594e6bd916f460a0633836341abce58af34`；当前 1329 文件源码：`4915b1286cce7f8780ac73586b81f98948d3999afb877606f10db01a26f2d8d0`。本轮改动 33 个产品和测试路径，保留原有工作区修改、暂存区和 `nul`，未自动提交、推送或部署。

## 当前源码验证

| 检查 | 结果 |
|---|---|
| Analytics 开启后端 | 3211 passed，12 skipped，87 warnings |
| Node | 718 passed，0 failed，0 skipped |
| Lint / build | 均 exit 0 |
| 源码稳定 | 四项检查前后 source/HEAD/index 相同 |
| 独立复核 | 33 个最新路径，三份结果全部消费，无未处置发现 |

跳过项未计作通过，warning 保留在原始日志中。字节未变的路径复用既有复核，新增改动重新复核，并以最终逐文件哈希校核覆盖。

## 逐项闭环

| 编号 | 问题 | 修复和验证 |
|---|---|---|
| REV-001 | Linux停止完成检查缺少父进程回收，可能卡在STOPPING | 父进程保留 Popen，由独立 waiter 执行 wait。回收 monitor 在 Popen 前就绪；无法启动则 FAILED 且不创建子进程，waiter 启动失败时由既有 monitor 回收。保留 pidfd 和进程组完成判断，验证异常、独立回收及两个 Windows 自然退出子进程。 收据：`.workflow/scratch/20261130-fix-P68-review-all-051631/perf-receipt.json` |
| REV-002 | 表单直接切到调试会读空或旧JSON草稿 | 只在离开活动 JSON 编辑模式时解析草稿；form/debug 保留最新表单值，非法 JSON 可继续编辑并阻止提交。覆盖模式矩阵、过期草稿和 radio 事件顺序。 收据：`.workflow/scratch/20261130-fix-P68-review-all-051631/fixR/monitor-receipt.json` |
| REV-003 | Appium保存把第一页选项当全集，拒绝有效的后页项目或安装包 | 项目和安装包每页 100 项逐页加载；实际 saveScene 创建/更新断言保留后页 ID 101 和 appium engine。隔离的 app_package=null 载荷 mutant 被新断言拒绝。 收据：`.workflow/scratch/20261130-fix-P68-review-all-051631/fixR/app-receipt.json` |
| REV-004 | 旧执行列表响应能覆盖当前execution_ids批次 | 执行结果与项目选项按请求代次、筛选、路由、账号和生命周期隔离。切换账号清空原项目选项/筛选、重置页码并重新加载；旧成功/错误响应不能覆盖当前状态。 收据：`.workflow/scratch/20261130-fix-P68-review-all-051631/fixR/app-receipt.json` |
| REV-005 | 计划project_ids字段每行增加一次查询，预取关系仍不能复用 | 计划 queryset 预取项目，project_ids 复用已加载关系；隔离数据库查询预算验证不再为每个计划增加项目 ID 查询。 收据：`.workflow/scratch/20261130-fix-P68-review-all-051631/plans-receipt.json` |
| REV-006 | 版本can_write字段逐版本聚合，列表新增N条权限查询 | 列表及项目版本端点用 EXISTS 批量计算所有关联项目写权限，包含隐藏项目；保留 detail 回退和实时成员权限变化验证。 收据：`.workflow/scratch/20261130-fix-P68-review-all-051631/fixR/versions-receipt.json` |
| PRE-001 | 创建计划会丢弃所选指派人员（HEAD既有问题） | 创建计划验证并持久化 assignees，约束活动用户及全部所选项目的可见范围，调用者仍需所有项目写权限。真实隔离 API/SQLite 验证保存和拒绝行为。 收据：`.workflow/scratch/20261130-fix-P68-review-all-051631/plans-receipt.json` |
| PRE-002 | 并发打开计划编辑时晚响应覆盖表单ID（HEAD既有问题） | 编辑详情和选项响应按表单会话及选定计划隔离，覆盖 A/B 乱序、关闭重开和失败响应，旧响应不覆盖当前草稿。 收据：`.workflow/scratch/20261130-fix-P68-review-all-051631/plans-receipt.json` |
| OBS-001 | 处理人目录完整返回的容量扩展风险 | 目录默认 20、上限 50 项，支持远程搜索及 scoped selected_id。列表、批量、表单和详情保留已选项，仅显式 selected:null 清除失效选择；缺失元数据和网络失败保留 ID/标签。列表卸载后禁止新目录请求和晚响应通知。 收据：`.workflow/scratch/20261130-fix-P68-review-all-051631/directory-receipt.json` |
| OBS-002 | Manual-report link regression only checks route-name text | 从真实报告模板读取两个按钮 click 绑定，调用真实 SFC handler 检查 router 目的地；移除或互换绑定的 mutant 被拒绝。 收据：`.workflow/scratch/20261130-fix-P68-review-all-051631/harness-receipt.json` |
| OBS-003 | Early unmount is registered for a second teardown | dispose 前置幂等 guard，以 finally 保证 scope.stop；显式清理和 t.after 重复调用时生命周期回调、stop 至多一次。 收据：`.workflow/scratch/20261130-fix-P68-review-all-051631/harness-receipt.json` |
| OBS-004 | CSV record terminators create empty records | 历史 CSV 使用 UTF-8 BOM 和单 CRLF，145 个非空记录（表头加 144 项），保留原始字节快照和验证等级。 收据：`.workflow/scratch/20261130-fix-P68-review-all-051631/artifacts-receipt.json` |
| OBS-005 | Matrix evidence cites gate JSON files omitted from the bundled archive | 历史 ZIP 补齐两份被引用门禁 JSON，24 份捕获文档引用可解析；CRC、内部 seal、原始嵌入包哈希通过，原包/CSV/报告快照保留。 收据：`.workflow/scratch/20261130-fix-P68-review-all-051631/artifacts-receipt.json` |

## 证据与实际环境边界

- 收据区分原始测试输出与 worker 记录摘要；最终完整检查使用当前冻结源码原始日志。先前检查与复核快照保留，未用作当前源码通过证据。
- SFC 测试编译真实 setup、使用 Vue 响应式和受控 IO，未替代浏览器 E2E。权限、保存和查询预算采用真实隔离 API/SQLite，未替代生产 MySQL 并发。
- 性能回收验证包括模拟 Popen/线程异常与两个实际 Windows 自然退出子进程，未发送 OS 信号，未启动 JMeter/Locust 或外部压测。
- 本机 Windows，Docker 不可用，WSL 状态探针返回 50，未建立可用 Linux 内核环境。真实 Linux pidfd、容器权限、Zombie/进程组清理未实机验收。Windows 或无 Linux pidfd/权限的平台仍不支持安全停止，依赖该能力的部署须另行实机验收。
- 生产 MySQL 多客户端并发、原生 UI/APP、AI provider、远端 HTTP/WS、Prometheus/通知、CI-MCP 沿用外部验收门槛。未读取真实凭据、未发真实通知，未部署。
- 原 harness 派工失败和目录部分交接均由 root 接手，失败或部分派工本身不计作修复完成。首轮 frontend message_end 524 仅用作问题追踪；最终采用重新确认的独立结果。复核发现的异常和覆盖缺口已补齐反例、修复并闭环。
- 旧 Nov29 浏览器与 144 项矩阵保留历史身份，仅修 CSV 格式与包引用；91 real_local_pass / 30 controlled_contract / 18 external_blocked / 5 not_applicable 不重算，不表示本轮新源码验收。原报告、CSV 和 ZIP 字节快照保留，历史修订包声明原源码并嵌入原始包。
- 新包收录当前收据引用的全部源码/测试文件（包括本轮未改动而被引用的文件）、原始日志、独立复核、33 路径基准差异、校验工具及依赖、源清单、原始问题证据和历史来源。未打包 .env、凭据、数据库或浏览器配置。

此前用户明确 deferred、且不属本轮 13 项的候选继续未修复、未验证：

- Collectionless scheduled request-owner candidate
- ReviewForm reused-route stale-save candidate

## 交付与复验

- 本轮闭环表：`docs/reviews/2026-11-30-testhub-review-all-fixes-matrix.csv`。
- 修正历史矩阵：`docs/reviews/2026-11-29-testhub-platform-usability-matrix.csv`。
- 当前证据包：`docs/reviews/2026-11-30-testhub-review-all-fixes-evidence.zip`。

使用与当前源码指纹一致的完整 checkout 复验：

```bash
python .workflow/scratch/20261130-fix-P68-review-all-051631/verify_all_fixes.py
```

校验器检查原始结果、13 项映射、当前哈希、逐文件复核、CSV/ZIP 引用，并通过内存篡改反例检查。Goal 最终状态由 host 重跑声明的五条命令决定；代码和证据闭环不表示生产放行。
