# TestHub Linux / MySQL 兼容性修复与回归（109）

**结论：六批兼容性修复通过本地及服务器复验。** 测试对象为 `38bf7d2` 加本地工作区，未发布。以文件清单而非 HEAD 单独标识版本。测试时没有替换现有部署，也没有打开真实设备、负载引擎、外部通知和模型调用。

## 结果

| 范围 | 原结果 | 修复后 | 说明 |
|---|---|---|---|
| Linux / MySQL 8.0.46 | 3594 通过、48 失败、3 跳过 | **3647 通过、0 失败、4 跳过** | 3651 项，87 警告，310.77 秒，独立测试库 |
| Linux / SQLite 3.34.1 | 3606 通过、24 失败、15 跳过 | **3636 通过、0 失败、15 跳过** | 3651 项，87 警告，135.90 秒 |
| Windows / SQLite | 3630 通过、15 跳过 | **3636 通过、0 失败、15 跳过** | 87 警告，203.95 秒 |
| MySQL 严格专项 | 11/13 | **17/17** | 0 跳过；独立运行，与全量有重叠 |
| Linux 前端 | 844/844 | **844/844** | 串行 Node 测试，lint 通过，Vite 构建通过（32.91 秒），仍有 >500 kB 分块提示 |

**按上轮失败清单比对**：原 MySQL 48 条中 47 条在 MySQL 通过。另 1 条 `test_sqlite_search_falls_back_to_name_without_json_contains` 此前在 `setUp` 阶段受事务影响失败，现已到达原有的数据库限定条件，在 MySQL 跳过、SQLite 通过。SQLite 原 24 条全部在 SQLite 通过。未把多环境测试重复相加。证据中的参数化测试按模块、方法名和实例数对齐，不存储输入参数和原始异常正文。

## 六批工作

1. **查询和 Python 兼容**：APP 元素按 ORM 做名称模糊查询及 MySQL/PostgreSQL JSON 标签精确包含，消除关联表同名字段歧义。正则替换同时接受旧版分组/字面量表示与 Python 3.12 的扁平捕获编号列表；先预算再拼接，保留超限以及未知捕获组拒绝。
2. **事务隔离**：流式响应关闭、监控任务连接清理等涉及真实连接生命周期的测试改用事务型测试。没有移除生产连接回收、数据库约束或授权断言。
3. **主键与性能准入**：不假设各数据库 `bulk_create()` 后都会将主键写回内存实例，按稳定字段重查。性能准入表的 `global` 行在测试库 flush 后可能缺失，非 SQLite 在准入事务内使用锁定的 `get_or_create`，首次创建也受事务保护，增加重复获取及回滚回归。首轮服务器专项 13/13 后的全量仍有 6 项因此失败，最终已复验。
4. **并发和方言测试**：调度后继者使用原子事务锁定读后再更新；APP 时间预算测试控制单调时钟，生产 deadline 不变；报表检查使用目标数据库的 JSON 数组长度函数，同时验证实际聚合值和 ACL。
5. **APP 子进程**：pytest 和原生工具不再复制父进程全部环境变量。仅把 Django/APP 必需配置通过专用启动输入提供给 pytest；Linux 使用匿名内存文件，其他平台使用自动删除的临时句柄。不要把此文件或原始配置打印到日志。真实子进程在 Linux 中以 `--collect-only` 成功收集预期流程，不代表已执行真机测试。
6. **跨环境复验**：严格专项保留原 13 条，加入性能准入、质量维护批量数据、报表方言和监控任务 4 条。复跑 `apps tests scripts/tests`，前端串行全量、lint 和生产模式构建。MySQL 全量使用新建的测试库，另验证迁移、表字段及行锁支持。

## 环境和边界

- Rocky Linux 9.7，Python 3.12.15，Django 4.2.7，MySQL 8.0.46，READ COMMITTED、utf8mb4_0900_ai_ci，Node 20.20.2。最终测试校验 1460 个白名单文件，前后无漂移；未传开发环境文件或真实业务数据。
- MySQL 关闭 TCP，只通过临时 Unix socket 访问，导入时区表。空库应用 167 项迁移、核对 195 个模型表和字段；Django check、无模型漂移、迁移计划为空。仍保留 `QualityFailure.dedupe_key` 的 `mysql.W003` 索引长度预警。没有在已有业务库升级或回滚。
- MySQL 的其他 3 条跳过为未配置真实 APP 设备以及未安装 Locust 才无法运行的 2 条用例；SQLite 还不支持 MySQL 的 12 条特性检查。未变更历史 OpenAPI 基线，未代替真实 CI、设备、模型、浏览器端到端、TLS/WSS 和上线验收。
- 两路以内执行。移除本轮服务器临时目录约 884 MiB，核实临时 UID 进程 0，原有容器运行数前后均为 25，磁盘可用空间恢复到约 6.6 GiB。

## 复验与证据

在独立测试环境安装各模块对应的依赖，指定隔离测试设置后运行，不要使用生产库或开发者配置。MySQL 专项需显式选择 MySQL 的 Django 设置；默认 `backend.test_settings` 使用 SQLite。

```bash
python -m scripts.ci_mysql_regression --report /tmp/testhub-mysql-regression.xml
python -m pytest apps tests scripts/tests -q -rs --tb=short --create-db
node --test --test-concurrency=1 frontend/tests/*.test.mjs
npm --prefix frontend run lint
npm --prefix frontend run build
```

- 本地脱敏逐用例结果：`.workflow/scratch/verify-109-P63/results-safe.json`，SHA-256 `643804e3c0bcafc5dda697fd44c98b7dd5519b50ff87ff281ee3a1ffd3ad8747`。
- [失败复验对照](109-linux-mysql-failure-closure.csv) · [可离线核验的证据包](109-linux-mysql-evidence.zip)。包含脱敏结果、测试文件指纹、失败对照和本地验证清单，不包含源码包、环境文件、原始日志或认证信息。
