# P1-7：性能退化与监控时间段关联

## 用途

性能执行报告在基线可比时，按实际保存的 `PerfMetricSample` 找出超过 `PerfBaseline.tolerance` 的采样区间。报告同时展示基线值、阈值、最差观测变化、区间内本地监控采样，以及可复制的绝对时间范围。

该关联只表示退化信号与这些采样在时间上重合，不能据此认定 CPU、内存或其他指标造成了退化。

## 可比性与阈值

后端在执行准备阶段，根据当时实际使用的环境配置和启用步骤目标生成 keyed HMAC-SHA256 指纹，并写入现有 `PerfExecution.load_snapshot._perf_observability`。环境配置和请求头不会作为这份观测元数据明文保存；执行详情序列化和对照快照会隐藏这段内部元数据。指纹依赖应用已有的 `SECRET_KEY`，不需要新增共享配置或数据库字段。密钥轮换会使跨轮指纹不一致，系统会保守地停止比较。

只有满足以下条件才进行基线退化判断：

- 当前执行与基线是同一场景下两次不同的已完成执行，且基线来源执行也属于该场景；
- 两次执行都有相同的执行时环境指纹。

旧执行没有指纹时返回环境可比性“未知”；指纹不同或场景不同时返回“不同”。这两种情况都不会给出已确认劣化结论或退化时间窗。没有基线指标或本地采样时分别明确返回缺失状态。

使用真实基线汇总指标和当前基线容忍度，默认容忍度沿用 `PerfBaseline.DEFAULT_TOLERANCE`：响应时间增加超过 20% 或 TPS 下降超过 15% 才算超过默认阈值。API 保存的自定义容忍度优先。比较严格使用 `>` / `<`，恰好等于阈值不会判为超限。

当前实现按 `avg_rt`、`p95_rt`、`p99_rt` 和 `tps` 计算采样窗口。对每个指标，连续已保存的超阈值采样组成一个窗口；已知存储采样间隔时，超过两倍间隔的断档会拆成不同窗口。窗口区间只覆盖已观测超阈值点，不推断未采样时段。

每次响应最多展示 100 个窗口；`window_count` 为全部窗口数，`windows_truncated` 表示是否截断。每个窗口携带对应的本地采样：活跃用户、TPS、响应时间分位数、错误率、压力机 CPU 和内存。长窗口最多返回首 60 点和尾 60 点，并用截断标记提示；总点数和起止时间仍覆盖完整已观测窗口。若执行开始时间缺失，复制文本使用相对秒偏移。

## API

- `GET /api/perf-testing/baselines/compare/?execution_id=<id>` 保留现有汇总对比，并新增 `comparable` 与 `environment.status/reason`。不可比时 `degraded` 和各指标 `degraded` 为 `null`，差异百分比仅作未验证的数值对照。
- `GET /api/perf-testing/executions/<id>/regression-windows/` 返回环境状态、评估状态、实际阈值、缺失指标和命中的时间窗。接口沿用执行记录的项目权限范围。

## Grafana 跳转

目前没有经信任的 Grafana 数据源/仪表盘配置，因此报告只提供可复制的时间范围，不拼接任意 Grafana URL，也不发起外网请求。后续只有在性能模块内存在可信、只读的 Grafana 配置时，才适合生成跳转链接。

## 验证

```bash
python -m pytest apps/perf_testing/tests/test_performance_window.py apps/perf_testing/tests/test_full_flow.py::ComparisonBaselineTest::test_set_baseline_and_compare -q --tb=short
node --test --test-concurrency=1 frontend/tests/performance-regression-window.test.mjs
```
