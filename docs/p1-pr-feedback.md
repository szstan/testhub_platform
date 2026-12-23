# PR/MR 本地质量反馈：信任边界与启用条件

GitHub PR 与 GitLab MR 的检查默认关闭。启用后运行独立的 `pr-regression` 测试集并生成原生流水线反馈，不使用 TestHub 服务身份，不连接 staging，不代表已完成整套 CI 或发布门禁。需要发布证据时，另走 [受保护分支试点](ci-quality-loop-pilot.md)。

## 启用顺序

1. **先发布可信基线**。在目标分支部署并审查 [guard](../scripts/ci_pr_guard.py)、[运行脚本与测试清单](../scripts/ci_quality_loop.py)、`scripts/ci-templates/`、`pytest.ini`、`conftest.py`、必跑测试、依赖文件和流水线定义。本次首次引入 guard 的变更不能依靠自身证明合格；基线不存在时拒绝运行，不回退到提交分支版本。
2. **先在平台外部配置保护，再开变量**。工作流和入口配置必须由目标仓库规则集、受保护的独立工作流或组级流水线策略约束，明确要求独立批准其变更。PR/MR 自己可修改的 YAML 不是可信根。无法提供保护时不要启用为必需检查。严禁在带内网路由、部署权限、真实数据或生产凭据的 runner 上执行候选代码。
3. 在隔离的临时 Linux 容器验证 `python:3.12-bookworm`、`git`、`/usr/bin/setpriv`，确认可信驱动能以 UID/GID 65534 启动低权限、无附加组、不可提升权限的测试子进程。宿主不应挂入 Docker socket。驱动要求容器初始用户可以降权，缺少条件则失败，绝不以特权身份执行候选测试。
4. 将对应平台的 `TESTHUB_PR_FEEDBACK_ENABLED` 设为字符串 `true`。可选 `TESTHUB_PR_FEEDBACK_TEMPLATE` 只能选择策略副本 `scripts/ci-templates/` 下的 Markdown 模板。先在非生产测试仓库试跑，分别确认成功、断言失败、跳过、缺少报告、测试清单缺项、策略不可用等结果，再决定是否设为阻断合并的必需检查。关闭变量时 job 可能显示 skipped，不得将其作为通过证据。

## GitHub

[PR 工作流](../.github/workflows/pr-quality-feedback.yml) 只用 `pull_request` 和 `contents: read`，标准 GitHub-hosted runner，checkout 不保留凭据。基线 `pull_request.base.sha` 和候选 `pull_request.head.sha` 分目录检出，依赖和驱动从前者读取，后者仅作为待测文件。摘要写入 Actions Job Summary，JUnit 和状态文件保留 14 天。不要改用 `pull_request_target` 执行 PR 代码。

## GitLab

[MR 模板](../scripts/ci-templates/gitlab-pr-quality-feedback.yml) 仅供 GitLab.com 隔离托管 runner；从受保护配置引用，保留 `test` 阶段。只允许同项目、非受保护源分支到受保护目标分支的 detached MR，保护状态和项目 ID 缺失、fork 或合并结果流水线均不运行。需要完整 Git 历史，并能解析 `origin` 目标分支；检查 `CI_MERGE_REQUEST_DIFF_BASE_SHA` 同为两侧祖先，再从该提交导出策略，基线落地前创建的旧 MR 可能需要更新分支。GitLab job ID 作为重试身份，报告通过 `artifacts:reports:junit` 提供。

项目和组级敏感变量必须设置为 protected，关闭 MR 对受保护资源的访问，禁用不必要的凭据与私有缓存。`inherit:variables: false` 不能代替这些设置。运行器使用 `env -i` 启动依赖安装与驱动，候选子进程使用固定白名单，不沿用任意组、项目或 runner 变量。

## 证据与限制

- 候选提交必须与预期 SHA 一致。临时目录只复制版本库跟踪的普通文件，不复制 `.git`；测试清单、必跑测试、pytest 配置和收集钩子来自可信基线。子进程不能通过正常继承获得平台命令文件、仓库 token、鉴权信息或代理变量。测试输出不直接写入流水线命令通道。
- 驱动读取有大小上限的普通 JUnit 文件，并核对必跑测试名。反馈命令复核项目仓库、提交 SHA、运行号、尝试号、套件与分片、报告路径和 SHA-256、用例数量与执行状态。只有进程正常退出、用例数量有效，且无失败、错误或跳过才可通过。运行或证据校验失败时不降级为成功。JUnit 是测试原始产物，不承诺自动脱敏；只能使用合成数据，限制产物访问与保留期。
- 测试名与哈希用于发现缺项及错配，不是独立签名，不能证明不可信代码的真实行为。低权限子进程不是完整的安全沙箱；必须另外保障宿主隔离、网络限制、不可变策略及仓库外部审批。检查本身不发送评论、不写平台状态 API、不触发部署。

## 离线检查

```bash
python -m pytest -q scripts/tests/test_ci_pr_guard.py scripts/tests/test_ci_quality_loop.py scripts/tests/test_ci_quality_evidence.py
```

测试覆盖环境白名单、可信测试替换、缺项拒绝、平台规则、报告及身份校验。Windows 本地演练只运行测试和反馈核心，不代表已实测 Linux 低权限容器或平台配置。
