# TestHub 首次接入：从失败到重跑复核

先用合成报告检验闭环，再申请接入真实仓库。这里不会要求真实项目凭据、联网调用模型或操作设备。计时从打开本页开始，到能解释第一次失败为止，30 分钟仅是试点目标。

## 离线演练（推荐）

在已安装开发依赖、隔离测试配置的检出目录中使用 Django 测试数据库。不要指向已有业务数据库。`QUALITY_INTELLIGENCE_ENABLED` 由测试单独开启，演练结束自动清理。

```bash
python -m pytest -q apps/executions/tests/test_improvement_pilot.py
```

它从 `docs/examples/` 读取 [失败报告](examples/testhub-pilot-failed.xml) 和 [恢复报告](examples/testhub-pilot-recovered.xml)，实际经过 Django 导入、提交后质量投影、同件重放、冲突拒绝、门禁、构建汇总接口，不访问 GitHub。测试断言见 [test_improvement_pilot.py](../apps/executions/tests/test_improvement_pilot.py)。

## 在获准的空白测试项目中手工核验

1. 准备两个手工用例，项目内的 `external_ref` 分别为 `pilot.login`、`pilot.refund`。本地演练自动创建；目标环境由项目负责人事先准备。标题不是关联键。仅在明确允许写入测试资产的项目操作。
2. 首页 → 我的工作台 → 发布证据核对。进入 CI 质量闭环，填测试项目 ID、格式 JUnit、构建 `pilot-build`、运行 ID `github:demo/shop:run:42:attempt:1:suite:backend:shard:0`，选择失败报告。应有 2 条关联、1 条失败。保存返回的 Job ID。输入或选择错误时不要拿上一次成功的报告替代。
3. 用相同 ID 和文件重复导入，Job ID 应不变。用相同 ID 换文件应拒绝，不能覆盖历史。执行发布门禁，失败与未匹配容忍值都设为 0；应返回不通过。质量智能启用后可在「CI」来源查失败、证据、人工复核记录。证据可能只是脱敏摘要和引用，不保证可下载原文件。
4. 将运行 ID 中的 `attempt:1` 改成 `attempt:2`，其他字段不变，导入恢复报告。这是新 Job。用首轮 Job 作基线，先比较，再评估门禁。应看到 `pilot.refund` 恢复；旧 Job 仍然失败。门禁评估前核对面板应提示缺证。
5. 搜索并选择 `pilot-build`，确认 2 次运行、1 个独立批次、1 个重跑恢复。若批次归属冲突、门禁过期、报告引用失效、还有未解决严重缺陷等，应先处理。若项目存在其他风险，不保证本次演练能变为待复核。关联版本后可按同项目版本查看多个构建。

## 读懂决策范围

- `GET /api/executions/builds/{id}/decision/?scope=build|version` 为只读提示，不写门禁。仅汇总已有记录；没有预期分片清单时，无法证明所有应运行的测试均已上报。超过 250 个 job 拒绝返回部分结论，请改查单个构建。版本视图包含直接关联版本的任务及该版本各构建的任务，不等于只取最后一次发布候选。
- 只把显式 GitHub 运行身份且构建相同的尝试合并。不同仓库、运行、套件、分片独立统计。首轮失败后恢复仍留痕；中间尝试缺失提示不完整。跨环境、跨项目结果不可当作互相验证。
- 阻塞表示存在失败、范围冲突、未通过门禁或严重缺陷；缺证表示材料不完整；待人工复核只表示已记录的批次满足本视图检查。未绑定版本的严重缺陷保守纳入，待回归不视为已关。三种状态都不是生产 GO。
- [真实 CI 试点](ci-quality-loop-pilot.md) 另需受保护的 ref、专用 runner 和项目级服务身份。由授权人员按 [发布交付清单](release-delivery-checklist.md) 完成真实验收。不要将示例数据当成生产报告。

## 维护与自动化

首页工作台展示本人活动计划、待评审、本人缺陷和本人提报的待回归项；项目失败数是可见项目近 7 天口径。管理范围内严重缺陷与未分派数仅对负责人和项目管理员汇总，系统管理员另见排队任务。链接进入已有模块，非自动执行命令。质量智能开关开启时可查看 7/30/90 天维护队列。CI 同名用例的出现序号不能证明真实重试，重试恢复列显示未知；真正 GitHub 重跑在构建视图核对。

APP 场景编辑器中，显式图片 `click` 可勾选「仅图片出现时点击」。示例为通用配置，不修改任何已存场景：

```json
{"type":"click","config":{"selector_type":"image","selector":"popup-confirm.png","skip_if_image_absent":true}}
```

正常识别且图片不存在才返回 `clicked=false, reason=image_absent`；匹配后点击一次。资源缺失、超时、识别异常、无效坐标和设备异常仍失败；不接管原生定位器或强制断言。该动作不计为业务断言。请另设独立的业务结果校验。新功能不要求替换已有 `image_exists_click`（主/备目标）或 `if`、`try` 步骤。
