# TestHub 平台自身性能与稳定性验证方案（V1.0 RC）

文档版本：1.0；拟制日期：2026-12-23；负责人、审核人、正式 SLA：【待确认】。这是有限低负载工程验证，不估算生产 DAU，不寻找容量极限。操作者已明确同意下述隔离范围。

## 1 项目概述

验证平台自身的用例查询、项目/套件读取、报告聚合及合成用例写入，在受限 CPU/内存、低到达率下是否有错误、积压或数据串项目。并行 Agent 上限与测试并发均为 2，但两者不是用户在线人数。APP、浏览器自动执行、AI、短信、邮件和部署写操作不进入负载。

## 2 架构和接口来源

109 物理环境为共享 Rocky Linux 9、4 vCPU/8 GiB，仍有 25 个其他运行容器。所有本轮服务置于独立网络、挂载和 PID 命名空间，只有 loopback；MySQL 8.0.46 使用私有 Unix socket，Daphne、Redis 和负载机共处同一临时目录、同一受限 cgroup。不是生产同构架构，没有独立负载机或读写分离。

完整静态清单见 [inventory.json](inventory.json)，由当前源码严格生成的 OpenAPI 枚举（GET/POST 等按方法和路径去重）。来源快照及摘要随最终验收证据保存。文档可证明当前启用功能下的 HTTP 声明，不覆盖 WebSocket、关闭开关、插件或所有动态路径。

| 接口 ID | 方法与路径 | 源码依据 | 本轮用途 |
|---|---|---|---|
| API-CASES | GET /api/testcases/ | apps/testcases/urls.py；views.py:TestCaseListCreateView | 200 条数据的首页查询 |
| API-PROJECTS | GET /api/projects/ | apps/projects/urls.py；views.py:ProjectListCreateView | 合成项目搜索 |
| API-SUITES | GET /api/testsuites/ | apps/testsuites/urls.py；views.py:TestSuiteListCreateView | 同项目套件 |
| API-REPORT | GET /api/reports/reports/dashboard/ | apps/reports/urls.py；views.py:TestReportViewSet.dashboard | 聚合报告 |
| API-CASE-CRUD | POST /api/testcases/；GET/PATCH/DELETE /api/testcases/{id}/ | apps/testcases/views.py | 仅本轮新建用例生命周期 |

工作流：合成身份 → 校验项目与种子 → 查询基准 → 查询混合 → 单独创建/修订/读取/删除合成用例。认证只在前置生成短期测试身份；不把 token、Cookie、密码写入结果，不对真实账户循环登录。

## 3 测试资源和数据

整组服务含负载机：**CPUQuota=100%（1 CPU）、MemoryMax=1800 MiB**。HTTP 工作槽 2；响应最多 1 MiB、5 秒超时、无重试。只运行顺序场景。Django 4.2.7、DRF 3.14、Python 3.12、MySQL 8.0.46、Redis；工具为受限标准 Python/requests 驱动，因本轮重在严格限制请求总数而使用明确的开放到达调度。

合成数据：一个独立用户、一个独立项目，200 条无敏感信息的手工用例、10 个套件、仅引用本轮数据的项目关系。写场景新增 5 条，用完删除；数据库和全部文件最终整体销毁。没有生产历史数据，不推断百万级索引、报表或真实账户隔离性能。

## 4 依据和原则

业务依据为实际路由、现有权限测试和本轮通过的业务回读。负载来自用户确认的安全上限，不是生产流量统计。请求目标率、实际启动、完成、错误、丢弃、排队延迟分开记录；槽位不足立即计为 dropped，不静默排队补发。采样 p95 仅描述本次小样本，不能据此作正式 SLA 判定。

## 5 场景设计

场景状态和参数见 [load-model.json](load-model.json)。`ready_for_script` 只说明脚本输入完整；运行还需本方案已确认的隔离和负载授权。

| ID | 类型 | 决策 | 负载和断言 |
|---|---|---|---|
| B-01 | 用例查询基准 | ready_for_script | 0.5→1→2 HTTP 请求/s，每档 30s；105 请求；结果项目一致且 count≥200 |
| M-01 | 查询混合 | ready_for_script | 同一阶梯，105 请求；四接口按请求轮转，约各 25%，仅探索配比；无5xx、项目与报告数量正确 |
| W-01 | 独立用例生命周期 | ready_for_script | 5 条顺序链×4 请求；每请求间隔≥0.5s；新建201、修订/读取200、删除204；共20请求 |
| M-02 | 并发读写混合 | gated | 需另行授权、独占身份和固定请求级比例；W-01 通过不等于并发读写通过 |
| S-01 | 4–8 小时长稳 | gated | 未获时长/资源授权，需持久 FD、内存、连接与磁盘曲线 |
| S-02 | 尖峰、故障重启 | excluded | 不在此次共享主机授权内 |
| S-03 | 大批量导入/导出 | gated | 需参数规模和内存/文件预算，以及错误恢复样本 |
| M-03 | 异步 API/UI/APP/性能执行吞吐 | gated | 单次链路已有部分功能验证，吞吐负载仍需引擎、设备和队列预算 |

计划业务请求总数 230，另有 4 次安全 GET 预检，**驱动硬上限 300**。测试前置造数通过隔离 ORM，不计业务负载或隐藏为成功样本。预计运行约 190 秒；无自动升至更高档。每档启动和完成数量必须核对，不达标不续压。无需跨线程 token 池，同一固定合成身份共享认证，故不代表多用户权限/会话负载。

## 6 判定与停止条件

已确认的保护条件：任一业务断言错误、丢弃、超时、非预期状态或阶段 p95>2000ms 时停止后续阶梯；CPU/内存由 cgroup 强制封顶。2s 是保护阈值，不是业务 SLA。每阶段记录实际启动/完成率及调度延迟、进程树资源峰值。没有 Prometheus/Grafana 采集时明确记录缺口，不能用主机其他项目的监控代替。

正式吞吐、错误率、RT、资源阈值：【待业务确认】。参考简单查询 P95 800ms、复杂查询 P95 1500ms、写入 P95 2000ms 只用于后续规划，不能自动放行。本轮不使用 DAU→TPS 公式，不以线程数等同用户数。

## 7 最终规则

仅当所有预期请求及业务状态正确、无排队/丢弃、资源未触发硬保护且停止清理成功，称“有限低负载验证完成”。即使全部通过也不证明峰值容量、性能上限、生产达标或内存无泄漏。gated/excluded 不进入通过分母，仍必须出现在覆盖缺口中。

## 8 风险

共享宿主、数据量小、同机负载机、缓存预热、单身份、30s窗口均会限制结论。新租约/数据库锁应另有真实并发正确性试验。未知/超时不从成功分母剔除。新建写入只允许本轮 project 和随机 marker，不接受任意路径或外部 URL。

## 9 执行计划

静态清单与预检 → 验证 cgroup/私有网络和空库 → 造数 → B-01 → M-01 → W-01 → 汇总与清理。异常保留失败记录，不为通过删减样本。下一次长稳或提高负载必须重新确认。

## 10 交付

接口清单、本方案、机器负载模型、[受限驱动](../../../scripts/testhub_self_smoke.py)、原始请求指标、资源摘要及最终验收结论。运行方法：协调器仅在自建实例中生成 fixture JSON 和临时 token，通过环境 `TESTHUB_SYNTHETIC_SMOKE_TOKEN` 提供给驱动，再执行 `python scripts/testhub_self_smoke.py --fixture <owned.json> --output <new-result.json>`。不填入真实 token，不把固定回环 origin 替换为部署或外部地址。

禁止在现网、其他项目、真实身份或未授权目标上执行；禁止修改驱动上限、忽略 dropped/失败，或将本轮结论用于正式容量承诺。
