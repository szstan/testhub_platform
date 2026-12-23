# CI 质量闭环试点 Runbook

这份 Runbook 用于 TestHub 第一个真实项目的 1～2 周 CI 试点。试点目标是验证结果关联、运行对比、发布门禁和失败反馈是否能进入日常研发流程。

## 试点前准备

需要项目负责人提供：

- TestHub 项目 ID；
- TestHub staging API 地址；
- 一个项目级 CI service token，保存为 CI secret；
- 测试仓库的 `external_ref` 规范；
- JUnit XML 或 Allure JSON 产物路径；
- 当前版本或上一次成功运行的 baseline job ID；
- 是否允许失败、未匹配和 flaky 的门禁阈值。

Token 只能放在 GitHub Actions Secrets、GitLab CI Variables 或 Jenkins Credentials 中。不要写入 YAML、仓库文件、日志或 TestHub 测试结果。

## 推荐 external_ref 规则

优先使用稳定、可读、项目内唯一的标识：

```text
checkout.login
checkout.payment.card
user.profile.update
```

测试标题可以修改，`external_ref` 应长期保持不变。结果中的 JUnit property 或 Allure `testCaseId` 应使用同一个值。

## 长期 CI token

普通 JWT access token 有效期有限，不适合作为长期 GitHub Secret。建议在 staging 上使用项目级 CI token：

```bash
cd /opt/testhub_platform
source venv-prod/bin/activate
python manage.py create_ci_token \
  --project-id 1 \
  --username staging_admin \
  --name github-pilot \
  --expires-days 90
```

命令只输出一次明文 token；不要把输出写入仓库、`.env`、日志或聊天。将输出直接保存为 GitHub Repository Secret `TESTHUB_TOKEN`。Token 只保存哈希，绑定项目，支持过期和撤销；CI 请求使用：

```text
Authorization: Bearer th_ci_...
```

查看 token 元数据（不会显示明文或哈希）：

```bash
python manage.py list_ci_tokens --project-id 1
python manage.py list_ci_tokens --project-id 1 --all
```

撤销 token：

```bash
python manage.py revoke_ci_token --project-id 1 --name github-pilot
```


仓库已经包含可手动触发的 `.github/workflows/testhub-quality-loop.yml`。它只接受 `workflow_dispatch`，先在托管 runner 检查所选 ref 已受保护，再进入带 `testhub-staging` 标签的 self-hosted runner。Repository Secret `TESTHUB_TOKEN` 只传给结果导入和门禁步骤；测试步骤不接收 token。工作流没有 PR 触发器，权限仅为 `contents: read`，不会向 PR 写状态或评论。

手动运行时输入 `project_id`、可选 `baseline_job_id`、allowlisted `test_suite` 和 `max_unmatched`（默认 `0`）。JUnit 文件在运行前清理，pytest 失败时仍会检查并导入本次生成的完整报告；随后仍以 pytest 原始退出码、零 skipped、导入结果和 gate 结果共同决定最终状态。收集异常、进程异常、未执行用例、空/残缺报告、导入失败或 gate 失败都会让工作流失败。摘要只记录脱敏后的运行身份、计数、退出码、TestHub job ID 和 gate 状态；报告与摘要状态以 run/attempt/suite/shard 为名上传为 14 天产物。

External run ID 固定由 repository、GitHub run ID、run attempt、suite 和 shard 构成。同一 attempt 的重传保持幂等；GitHub rerun 会产生新 attempt；相同 commit 的 build reference 仍使用同一 SHA，供同一构建下聚合。当前 workflow 使用 shard `0`。

`.github/workflows/ci.yml` 的 MySQL 8 专项连接真实 MySQL 8.4 service，覆盖套件行锁、计划/结果并发、取消、资产修订、项目访问权限、用户注册锁、JSON 查询和手机号排序规则。专项会在执行前确认数据库 vendor/version，并拒绝 JUnit 中任何 skipped 或不完整报告，防止 SQLite 条件跳过后误绿。前端 job 执行 `frontend/tests` 下所有 `*.test.mjs`。

## GitHub Actions

试点使用仓库内的 `.github/workflows/testhub-quality-loop.yml`。不要把它改成外部 `pull_request` 触发，也不要在不受信任的 PR job 中引用 `TESTHUB_TOKEN`。先在 protected ref 上手动运行，检查 Actions 摘要和保存的 JUnit/state 产物，再根据真实关联结果决定是否继续试点。当前没有启用 PR Check、PR 评论或其他对外写入。

另有默认关闭的 GitHub PR / GitLab MR 本地质量反馈模板，启用条件与信任边界见 [P1-8 PR/MR 质量检查反馈](p1-pr-feedback.md)。该反馈只代表本地测试与 JUnit 证据，不代表 TestHub 导入或 release gate。

若将流程移植到其他仓库，触发器应限于受信任的手动或受保护分支事件；先用不含 secret 的 hosted job 验证 ref，再调度受信 runner。把 token 只注入导入和 gate 进程，测试进程、外部 fork 和 PR 检查都不应获得 token。保留 JUnit 生成、导入与门禁的独立状态，并让最终步骤在任一步失败时返回非零。

当前仓库的 `.github/workflows/testhub-quality-loop.yml` 是完整、受保护 ref 的可执行样例。简化流程容易遗漏 pytest 原始退出码、JUnit 完整性校验和失败最终化，因此这里不再提供可直接复制的代码段。

`--base-url` is a global CLI option and must precede the subcommand. The CLI reads a token from `TESTHUB_TOKEN`; never pass it as a command-line argument or print it in logs.

## GitLab CI

GitLab 的 protected/masked variables 只用于受保护 ref 的受信任 pipeline。对 fork 或未受信任的 MR pipeline 不提供 staging token，也不要让它们在受信 self-hosted runner 上执行。

配置 protected/masked CI variables：

- `TESTHUB_BASE_URL`；
- `TESTHUB_TOKEN`；
- `TESTHUB_PROJECT_ID`；
- `TESTHUB_BASELINE_JOB_ID`。

```yaml
stages:
  - test
  - quality

testhub-results:
  stage: test
  image: python:3.12
  script:
    - pytest -q --junitxml=test-results.xml
    - |
      python scripts/testhub_ci.py --base-url "$TESTHUB_BASE_URL" import-results \
        --project-id "$TESTHUB_PROJECT_ID" \
        --format junit \
        --external-run-id "gitlab-$CI_PIPELINE_ID" \
        --build-reference "$CI_COMMIT_SHA" \
        --file test-results.xml > testhub-import.json
  artifacts:
    when: always
    paths:
      - test-results.xml
      - testhub-import.json

quality-gate:
  stage: quality
  image: python:3.12
  needs: [testhub-results]
  script:
    - |
      python scripts/testhub_ci.py --base-url "$TESTHUB_BASE_URL" release-gate \
        --job-id "$(python -c 'import json; print(json.load(open("testhub-import.json"))["job_id"])')" \
        --baseline-job-id "$TESTHUB_BASELINE_JOB_ID" \
        --max-failed 0 \
        --max-unmatched 0
```

## 试点观察指标

每天记录：

- CI 自动关联率；
- unmatched 结果数量和比例；
- 重复导入次数；
- gate 通过/失败次数；
- gate 误阻断次数；
- 平均结果导入时间；
- flaky 用例数量；
- 失败分类分布；
- 从失败到缺陷草稿的时间。

建议试点目标：

- 自动关联率 ≥ 95%；
- unmatched ≤ 5%；
- 重复导入不产生重复 job/step；
- gate 失败有明确 case、signature 和 artifact；
- 试点结束前至少完成一次真实发布门禁。

## 50 人内网 pilot 运行边界

适用于 TestHub CI pilot 的受控内网使用：

- TestHub backend 只绑定 staging 主机回环地址 `127.0.0.1:18002`；Nginx 对外提供 `18003`。
- 防火墙只允许 `192.168.1.0/24` 访问 `18003`；不要把该端口放到公网、访客 Wi-Fi 或未受控 VPN。
- 当前 pilot 使用 HTTP。长期 token 只能在受控内网中使用，并应按轮换周期重新创建和撤销。
- 当前 release 保留 rollback 目录；上线前应确认数据库备份属于当前 release 和当前 staging 数据库。历史 testall 备份不能替代本次 release 的新备份。
- pilot 默认使用 allowlisted `test_suite`；测试命令不再从 workflow 输入自由执行。`max_unmatched` 在 external_ref 物化后应设置为 `0`。

APP authenticated smoke、TLS/WSS、证书、公网访问和外部设备不属于内网 CI pilot，必须单独授权。

## 试点结束决策

试点结束后只做三种决策：

1. **扩大使用**：指标达标，接入更多项目；
2. **调整规则**：关联率或门禁误报不达标，先修规则；
3. **暂停功能**：团队不使用或无法提供稳定结果，保留 API 但暂停扩展。

APP authenticated smoke 和 TLS/WSS 不属于本 Runbook 的默认步骤，必须按照 `docs/staging-release-gates.md` 单独授权和执行。
