# AstralPilot / Marvis 当前执行状态

- 更新时间：2026-12-02T16:21:34Z
- 执行软件：Marvis
- 项目：AstralPilot（星穹领航）
- 根目录：D:\xiix
- 权威执行指令：MARVIS_PROMPT.md
- 启动消息：MARVIS_STARTUP.md
- 最终成果验收标准：ACCEPTANCE.md
- 当前总目标状态：not_complete

## 启动顺序

1. 读取 MARVIS_PROMPT.md。
2. 读取 MARVIS_STARTUP.md。
3. 读取本文件、ACCEPTANCE.md、github_sync.json、handoff.json。
4. 当前 MARVIS_PROMPT.md 与历史 handoff 内嵌 objective 冲突时，以 MARVIS_PROMPT.md 为准。
5. github_sync.json 为 not_configured 时，先执行只读 GitHub 预检并请求用户确认仓库配置；确认前不得创建仓库、初始化 Git、提交、推送或开始新业务功能。

## 当前审计

- 最终审计：data/reports/objective_completion_audit/report.json
- 最终成果验收：ACCEPTANCE.md
- 状态：not_complete
- 检查总数：18
- 通过：10
- 失败：6
- 阻塞：2
- 全量回归：通过（1722 passed、8 skipped）
- 当前环境启动冒烟：CLI info、GUI launcher check、offscreen mock GUI smoke 均退出码 0
- 最终验收报告：已生成 `data/reports/final_acceptance/report.json` 与 `data/reports/final_acceptance/summary.md`（2026-12-01，结论仍为 not_complete）；两份报告已纳入 Git 版本控制，但不得据此宣称验收完成。
- 阻塞项：
  - runnable_round_delivery
  - measured_error_closure
  - six_section_reports
  - path_elimination
  - real_independent_corpus
  - real_model_evaluation
  - real_task_closure
  - github_sync

## 已知证据完整性问题

- objective_034_independent_reverify 的轮次报告和 regression_gate_blocked.md 在账本登记后被追加 AIGC 元数据，导致实时轮次审计失败关闭。
- 不得通过修改哈希、删除失败证据或把失败改成通过来掩盖该问题。
- 对应测试已更新为严格检查该已知失败必须被报告。

## GitHub 状态

- 状态：synced（详见 `github_sync.json`）
- GitHub CLI：已登录 `pared2021`；keyring 令牌可用，`gh auth git-credential` 正常返回凭据。2026-12-02 本机 DNS 变更期间 `api.github.com` 被解析到 web 节点，`gh auth status` 一度误报令牌无效。
- 当前目录：是 Git 仓库，分支 `main`，初始提交 `16ee467`
- remote：`origin` -> `https://github.com/pared2021/astralpilot.git`，已设置上游跟踪 `origin/main`
- 仓库：`https://github.com/pared2021/astralpilot`，public，默认分支 `main`，许可证 MIT
- 是否已获创建/推送授权：是；用户 2026-12-02 在会话中明确确认新建公共仓库并推送，记录在 `github_sync.json.authorization`
- 已推送内容：仅已提交的受控文件（初始 605 个），约 20.4 GB 未跟踪日志/数据集/模型备份/pytest 缓存不入库
- 预检证据：`data/reports/handoff/github_preflight_20261202.log`
- 下一动作：清理或忽略未跟踪产物后重跑审计；在此之前审计的 `github_sync` 项会因 `unexpected dirty files after sync` 判为失败

## 交接验证状态

- handoff.json：已按当前 MARVIS_PROMPT.md 和最新最终审计重建。
- handoff 校验：failed_known_evidence
- 唯一剩余失败：objective_round_audit 实时重算失败，源于 objective_034_independent_reverify 的既有证据哈希漂移。
- 冒烟测试：通过。
- 运营启动：使用本 PROJECT_STATE.md；不得宣称 handoff 已验证通过。
- 完成状态：继续保持 not_complete/blocked。

## 下一最小动作

- 全量回归（2026-12-02）：1719 通过 / 1 失败 / 8 跳过，退出码 1。唯一失败项 `tests/test_audit_objective_rounds.py::test_project_objective_round_ledger_is_valid`，根因是 `objective_032_github_sync_contract` 把 `github_sync.json` 的旧哈希钉为必需证据，而同步必须改写该文件；需用户决定：补登新轮次重新绑定哈希，或在审计器里把生命周期状态文件改为免哈希。

1. 处理未跟踪产物：约 20.4 GB 日志、数据集、模型备份、pytest 缓存共 750+ 条未跟踪路径。需要用户决定是补 `.gitignore` 规则还是清理目录；在处置之前，`github_sync.json` 的校验会持续报 `unexpected dirty files after sync`，`scripts/handoff.py` 的 `load_github_sync_state` 会因此抛错，无法重建交接产物。
2. 采集 `daily_training` 与 `sign_in` 目标的真实截图批次，推进 F-11 真实语料与 F-12 真实模型评测。
3. 定位第 34 轮遗留的全量回归执行顺序依赖（76 个 ERROR 的触发文件未定位）。
4. 复核 `objective_034_independent_reverify` 的证据哈希漂移，按只追加规则记录处置结论，不改写历史证据。

## 不得重复

- 不重做已完成的同类项目研究和版本踩坑复盘。
- 不重复搭建真实截图 intake、评测、数据集构建、preflight 和受控训练入口。
- 不用 fixture/mock 填充真实独立覆盖。
- 不在 learning-first 下发送真实键鼠输入。
- 不覆盖失败证据、历史报告或用户未提交工作。
