# 全量变更代码 Review 与修复记录（2026-12-02）

本次 Review 覆盖从 `a7c7725` 到 `dc63bea` 的 164 个已推送改动文件，并纳入本轮修复后新增或修改的 6 个代码/测试路径及审查交付物，最终提交范围为 170 个路径。工作区最终门禁结束前保持本地操作，不包含外部请求、部署或推送。

## 初始发现与修复

本次复核发现 11 个真实问题，全部已修复并有针对性回归：

| 维度 | 问题 | 处理 |
|---|---|---|
| security | 缺陷指派接口和写入 serializer 接受项目外账号，可直接授予缺陷可见性 | 服务端统一限制活动项目成员/所有者；新增直接指派、创建和验证人回归 |
| security | 只读项目成员可将 execution source binding 迁移到自己可写的项目 | 更新同时检查原项目和目标项目写权限；新增双向迁移回归 |
| correctness | ReviewForm 保存期间的旧响应可影响当前草稿 | 保存会话、路由代次和当前草稿隔离，表单保存期间禁用输入 |
| correctness | 旧测试计划更新响应可关闭并清空另一个计划的编辑框 | 保存代次和计划 ID 绑定；新增 A/B 计划迟到响应回归 |
| correctness | 缺陷新建表单卸载后仍可在旧校验完成时创建记录 | 提交代次、卸载状态和路由归属贯穿校验、写入、附件和导航 |
| correctness | 缺陷附件上传成功后可能永久保持 loading | 上传请求单独持有状态代次；新增连续两次上传回归 |
| correctness | 缺陷换项目后可继续保存旧处理人 | 前端保留草稿但服务端强制校验目标成员归属；新增越权回归 |
| correctness | UI 套件旧保存响应可关闭并清空新套件编辑框 | 保存代次、套件 ID 和项目范围绑定；新增迟到响应回归 |
| maintainability | SFC 测试 harness 的卸载顺序与异常传播偏离 Vue | 调整为 beforeUnmount → scope.stop → unmounted，并隔离单个 hook 异常；新增顺序断言 |
| maintainability | 测试计划用例只检查字段文本，未证明字段可写 | 增加真实组件 POST/PATCH payload 断言，后端已有持久化回归 |
| best-practices | 两个已交付证据 verifier 接受空 manifest、空 gate 和空 evidence list | 增加 schema、非空列表、source count 和 evidence count 校验；更新 ZIP、收据及负例探针 |

性能 Review 没有确认新的性能或 liveness 缺陷。历史证据包的时间和源码身份保持原样，按其报告限定使用范围。

## 覆盖情况

- OCR range preview：164 个提交范围路径，131 个可静态审查路径，33 个工具层排除项均有记录。
- 加上本轮修复路径后，最终覆盖清单为 170 个路径，全部标记为 reviewed 或具有明确 skip 原因。
- 安全与性能 Review 由独立 reviewer 完成；正确性、架构和最佳实践中部分派工因网关 502/重放保护失败，由主流程使用当前源码、隔离反例和完整门禁补齐。失败派工不作为通过证据。
- 历史 ZIP 通过 CRC、清单和 receipt 审计；当前两个证据包的 verifier 负例已证明会拒绝空 manifest 和空门禁列表。

## 最终验证

- 后端、顶层测试和交付脚本：**3381 passed，12 skipped，87 warnings**。
- 前端 Node 全量：**759 passed，0 failed**。
- ESLint：exit 0。
- Vite 生产构建：exit 0。
- Git diff check：通过。
- 复核定向前端测试：**47 passed**。
- 复核定向后端测试：**631 passed，4 skipped**。

跳过项和 warnings 保留原始记录，不计为通过。Linux pidfd、MySQL 并发、真实设备/引擎、外部 AI、Prometheus、通知和部署拓扑仍需对应环境验收。

## 交付

本轮 Review 产物保存在 `.workflow/scratch/20261201-review-all-pushed/`，包括范围、六维分组、发现、覆盖、OCR 规则和原始门禁日志。此前两份证据包已更新其离线 verifier，收据 SHA 已同步更新。

当前修复已提交并推送。最终提交为 `bbc1853`，远端 `origin/fix/windows-pytest-stdio` 与本地一致；未执行生产部署。
