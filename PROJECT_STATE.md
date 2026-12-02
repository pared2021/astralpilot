# AstralPilot / Marvis 当前执行状态

- 更新时间：2026-12-01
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
- 最终验收报告：生成中；尚未生成最终 report.json/summary.md，不得宣称验收完成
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

- 状态：not_configured
- GitHub CLI：已登录
- 当前目录：不是 Git 仓库
- 是否已获创建/推送授权：否
- 下一动作：confirm_github_repository_configuration

## 交接验证状态

- handoff.json：已按当前 MARVIS_PROMPT.md 和最新最终审计重建。
- handoff 校验：failed_known_evidence
- 唯一剩余失败：objective_round_audit 实时重算失败，源于 objective_034_independent_reverify 的既有证据哈希漂移。
- 冒烟测试：通过。
- 运营启动：使用本 PROJECT_STATE.md；不得宣称 handoff 已验证通过。
- 完成状态：继续保持 not_complete/blocked。

## 下一最小动作

1. 按 ACCEPTANCE.md 完成并校验 `data/reports/final_acceptance/report.json` 和 `summary.md`，逐项列出 F-01 至 F-12、Q-01 至 Q-10 的 passed/failed/blocked/unverified 状态。
2. 运行 `gh auth status` 确认当前账号。
3. 向用户确认账号/组织、仓库名、private/public、描述、许可证、默认分支和非代码上传范围。
4. 将明确授权写入 github_sync.json。
5. 仅在确认后创建仓库、初始化 Git、审查文件、提交并推送一次。

## 不得重复

- 不重做已完成的同类项目研究和版本踩坑复盘。
- 不重复搭建真实截图 intake、评测、数据集构建、preflight 和受控训练入口。
- 不用 fixture/mock 填充真实独立覆盖。
- 不在 learning-first 下发送真实键鼠输入。
- 不覆盖失败证据、历史报告或用户未提交工作。
