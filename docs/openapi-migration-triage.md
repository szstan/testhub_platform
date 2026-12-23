# P84：MySQL 历史 OpenAPI 差异分流

## 核实结果

使用 P80 的基线、MySQL OpenAPI 和历史清单重算后，`find_breaking_changes` 输出与 `mysql-historical.txt` 中 2666 条差异按顺序完全一致。清单共 2667 行：首行是检查器标题，余下 2666 行是差异项。没有忽略、改写或合并原始项。

| 分类 | 数量 |
| --- | ---: |
| 请求 | 625 |
| 响应 | 1464 |
| 公共组件 | 576 |
| 操作级（删操作） | 1 |
| 合计 | 2666 |

JSON 中的引用解析在基线和 MySQL 文档上递归追踪 `$ref`，得到 384 个不同受影响操作；2666 项都至少关联到一个操作。它说明契约结构中的引用关系，不代表这些操作有线上调用。

高频差异族包括：字段移除 1870、schema 类型变化 297、枚举新增 133、响应约束放宽 106、必填字段新增 66、枚举移除 51、请求约束收紧 41、正则变化 37、响应字段改为可选 28、请求体改为必填 16、响应状态移除 10、公共组件移除 8、必填参数新增 2、操作移除 1。公共组件会包含在这些差异族中，因此族计数与上表的分类计数不能相加。

常见重复字段包括请求中的 `writer_model_config`、`writer_prompt_config`、`reviewer_model_config`、`reviewer_prompt_config`（各 33 项），以及响应中 `created_by` 嵌套用户字段（多个字段各 25 至 28 项）。这些是 OpenAPI 差异形状，不足以证明实际序列化器或数据库发生了相同变化。

## 确认与待核对

所有项的 `openapi_diff_status` 是 `confirmed_by_exact_recomputation`：证实的是基线和当前 YAML 之间存在该声明差异。所有项的 `runtime_impact_status` 和 `cause_verification` 仍为待核对。工具没有生成新 schema，也没有发 HTTP 请求、检查部署流量或推断调用方实际使用情况。`candidate_root_cause_family` 是可审阅的差异族；每族提供一条迁移动作，不能替代序列化器、运行时样本和旧调用点的核验。

现有旧调用契约证据：基线包含 `POST /api/api-testing/test-suite-requests/`，当前 YAML 已没有此操作；当前文档包含 `POST /api/api-testing/test-suites/{id}/add-requests/`，请求体声明 `request_ids`。既有 [兼容性复核](openapi-compatibility-review.md) 也记录了旧操作和此迁移方向，并要求核验套件/请求授权、项目归属与排序。这证实历史契约及文档化迁移路线，**不证明线上仍有旧客户端调用**；本次输入没有客户端代码清单或调用日志。

已有复核文档还记录嵌套用户资料改为目录摘要、未知状态不得当作成功。P80 差异中可见多条嵌套用户字段移除和枚举新增，与该提示相符。对它们的运行时表现仍需检查真实 serializer/响应。客户端的实际迁移重点：

- 将旧的套件请求操作迁移至 `add-requests`，提交 `request_ids`；发布前核验权限、归属、排序和旧客户端调用点。
- 把响应枚举解析改为容忍未知状态，例如 `CANCELLED`、`unverified`；未知状态不得映射为成功。
- 对移除的嵌套字段允许缺失，只展示当前授权返回的资料；不要为兼容旧 UI 扩大用户资料暴露范围。
- 重新生成受影响 SDK，并对 297 个类型差异、16 个请求体必填差异和约束变化逐项验证 JSON 样本及有效/无效边界。schema 变化本身不证明运行时线协议也变化。

## 运行时迁移抽查（独立于离线归类）

`P80-0193` 是唯一的操作删除。仓库内 `frontend/src/views/api-testing/AutomationTesting.vue` 使用 `test-suites/{id}/add-requests/` 传 `request_ids`，已有成员的 PATCH/DELETE 仍走 `test-suite-requests/{id}/`。`apps/api_testing/test_suite_member_mutations.py` 的迁移回归在隔离 Django 中验证：旧 POST 405；同一用户拥有两个项目时，混合项目批次仍 400 且无部分写入；有效新增 200，禁用后重复新增保留原 ID、顺序和禁用状态，删除 204。`frontend/tests/api-test-suites.test.mjs` 验证前端调用契约。两类断言均不执行目标业务请求，也不证明仓库外的旧 SDK 已完成迁移。

## 可重复执行

在仓库根目录运行离线分流：

```bash
python -X utf8 scripts/openapi_migration_triage.py --baseline docs/openapi-contract-baseline.yaml --current .workflow/scratch/remaining-P80/mysql.yaml --historical .workflow/scratch/remaining-P80/mysql-historical.txt --output .workflow/scratch/remaining-P84/contract/p80-mysql-triage.json
```

工具直接复用 `scripts.api_contract_check.find_breaking_changes`。历史文件标题、行格式、项目数量、排序或内容任一不匹配时，命令以失败结束且不写报告。结果文件内每项保留 `P80-####`、历史文件物理行号、原始完整差异、请求/响应/组件/操作分类、受影响操作、候选根因族、建议动作和待核实状态。`cause_families` 按检查器差异族归并，`repeated_signatures` 只归并同分类、同变化种类和同 schema 路径；它们用 `item_ids` 回链成员，单项签名仍在 `items` 内保留。报告还记录三份输入的 SHA-256。

仅回归新工具的独立离线测试：

```bash
python -X utf8 -m pytest -q scripts/tests/test_openapi_migration_triage.py
```

除精确复算、分类和引用回链外，测试也验证禁止报告输出覆盖基线、当前 schema 或历史清单。唯一签名的 `signature_group_id` 为 null；重复签名可在 `repeated_signatures` 中查到。离线工具成功只代表归类成功，不能替代原兼容性门禁。

## 结果与范围

机器可读的脱敏复核结果：`.workflow/scratch/remaining-P84/contract/verified.json`。它仅含 schema 差异描述、路径/操作名、分类和输入哈希，没有请求数据或凭据。独立工具为 `scripts/openapi_migration_triage.py`，回归为 `scripts/tests/test_openapi_migration_triage.py`。

限制：未核实线上响应、数据库/依赖版本、实际客户端使用、授权、兼容窗口或每项差异的代码根因；这些仍是发布迁移的待办证据，不可据此放行历史兼容门禁。
