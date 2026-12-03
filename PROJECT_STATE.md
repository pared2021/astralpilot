# AstralPilot / Marvis 当前执行状态

- 更新时间：2026-12-03T17:22:46Z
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
- 通过：11
- 失败：6
- 阻塞：1
- 全量回归：通过（2026-12-03 17:07Z 复测：1731 passed、8 skipped，退出码 0，用时 254.64s）。审计器 `run_full_regression` 现固定 `--basetemp`，绕开本机 `%TEMP%\pytest-of-Administrator\pytest-current` 符号链接无法删除导致的 `PermissionError: [WinError 5]` 假失败。
- 目标内轮次账本：34 轮，29 通过 / 4 部分 / 1 失败（`objective_034_independent_reverify`），`rounds_failed` 仍为 1；生命周期状态文件 `github_sync.json` 与 `.gitignore` 的内容哈希漂移按豁免处理并写入 `state_artifact_drift` 公开披露。
- 当前环境启动冒烟：CLI info、GUI launcher check、offscreen mock GUI smoke 均退出码 0；`scripts/handoff.py verify --run-smoke` 的冒烟入口 `python -m astralpilot.cli info` 退出码 0
- 最终验收报告：已生成 `data/reports/final_acceptance/report.json` 与 `data/reports/final_acceptance/summary.md`（2026-12-01，结论仍为 not_complete）；两份报告已纳入 Git 版本控制，但不得据此宣称验收完成。
- 阻塞项：
  - runnable_round_delivery
  - measured_error_closure
  - six_section_reports
  - path_elimination
  - real_independent_corpus
  - real_model_evaluation
  - real_task_closure

## 已知证据完整性问题

- objective_034_independent_reverify 的轮次报告和 regression_gate_blocked.md 在账本登记后被追加 AIGC 元数据，导致实时轮次审计失败关闭。
- 不得通过修改哈希、删除失败证据或把失败改成通过来掩盖该问题。
- 对应测试已更新为严格检查该已知失败必须被报告。
- `objective_032_github_sync_contract` 曾把可变生命周期状态文件 `github_sync.json` 的 SHA-256 钉为必需证据，任何 `not_configured -> synced` 合规迁移都会造成哈希漂移并把 `rounds_failed` 抬高。2026-12-03 起 `scripts/audit_objective_rounds.py` 用 `LIFECYCLE_STATE_ARTIFACTS` 只豁免“哈希相等”这一条：文件必须存在、必须保留首次登记的哈希值，漂移写入 `state_artifact_drift` 公开披露；代码、测试、日志与轮次报告的哈希绑定不变。历史记录未改写。
- 同一轮 `objective_032_github_sync_contract` 也把 `.gitignore` 钉为必需证据（登记哈希 `48829fc7f2dd…`）。忽略规则本身要随仓库卫生决策演进（2026-12-03 用户决定把本地运行产物移出 git 可见状态），因此 `LIFECYCLE_STATE_ARTIFACTS` 扩到精确固定集合 `{github_sync.json, .gitignore}`，豁免语义与上面完全一致，不做通配、不放宽其它证据；当前披露的两条漂移见 `data/reports/objective_round_audit.json` 的 `state_artifact_drift`（`github_sync.json` 83f4b422156e→、`.gitignore` 48829fc7f2dd→）。新增 5 个测试锁定该语义。
- `.gitignore` 原先的 `*token*` / `*password*` / `*passwd*` / `*secret*` / `*credential*` / `id_rsa*` 是无锚定子串通配，`git check-ignore -v --no-index` 证明它们会命中 `astralpilot/learning/token_budget.py`、`tests/test_credentials.py` 这类源码文件名（当前 608 个受控文件恰好都不命中，所以没有既存损害，但新加的同名源码会被静默吞掉）。2026-12-03 收改成“只可能是凭据”的规则：目录名规则（`secrets/`、`.ssh/`）、完整文件名（`id_rsa`、`id_rsa.*`、`credentials.json`）、后缀规则（`*.token`、`*.credentials.json`、`*.pem`）。改后抽查：源码类文件名全部不再命中，凭据类路径（含嵌套目录）全部仍被忽略，608 个受控文件命中数 0，`git status --porcelain` 未跟踪条目 0。

## GitHub 状态

- 状态：synced（详见 `github_sync.json`）
- GitHub CLI：已登录 `pared2021`；keyring 令牌可用，`gh auth git-credential` 正常返回凭据。2026-12-02 本机 DNS 变更期间 `api.github.com` 被解析到 web 节点，`gh auth status` 一度误报令牌无效。
- 当前目录：是 Git 仓库，分支 `main`，初始提交 `16ee467`，同步账本提交 `8ff5d33`，审计器修复 `457ad24`，本轮 `b5edb2a`（忽略规则锚定化 + `.gitignore` 豁免 + 测试）、`33a9a28`（状态文档与首轮证据）、`b78f346`（33a9a28 时点的最终审计与交接证据）；`main == origin/main`，608 个受控 blob（`git ls-files` 数量本轮未变）。已推送的最新提交以 `github_sync.json.last_successful_commit_sha` 为准。
- remote：`origin` -> `https://github.com/pared2021/astralpilot.git`，已设置上游跟踪 `origin/main`
- 仓库：`https://github.com/pared2021/astralpilot`，public，默认分支 `main`，许可证 MIT
- 是否已获创建/推送授权：是；用户 2026-12-02 在会话中明确确认新建公共仓库并推送，记录在 `github_sync.json.authorization`
- 已推送内容：仅已提交的受控文件（608 个）。约 20.4 GB 本地日志/数据集/模型备份/pytest 缓存一律保留在磁盘上，只通过 `.gitignore` 移出 git 可见状态，不删除、不移动、不 `git clean`、不入库。
- 预检证据：`data/reports/handoff/github_preflight_20261202.log`
- 下一动作：无（`github_sync` 已于 2026-12-03 转 passed：`validate_github_sync_state` 实时复核错误列表为空，`unexpected dirty files after sync` 随未跟踪产物被 `.gitignore` 覆盖并提交后消失）

## 交接验证状态

- handoff 构建：`python scripts/handoff.py build` 首次退出码 0（2026-12-03 17:12Z，`status: built`，178 个证据文件，源码树 SHA-256 `9f20f9d6d39e980fc32bb108ee976c6cc2f30a12b1b1a90978426cb74eab0dde`），`handoff.json` 与 `HANDOFF.md` 不再是 2026-12-01 旧快照。此前的两道门槛都已解除：`scripts/handoff.py:393` 的“最终审计未包含已通过的全量回归”随 `full_regression` 转 passed 解除；`scripts/handoff.py:615` 的 `load_github_sync_state` 抛 `unexpected dirty files after sync` 随忽略规则入库解除。
- handoff 校验（提交内状态实测，2026-12-03 17:20Z）：`python scripts/handoff.py verify --root "D:/xiix" --handoff "D:/xiix/handoff.json" --run-smoke` 退出码 1，只剩 **1 条**错误 `objective round audit failed on recomputation`（`objective_034_independent_reverify` 既有证据漂移，未修，不得改写历史）；24 个必需字段、178 个证据文件哈希、源码树哈希、冒烟入口 `python -m astralpilot.cli info`（退出码 0）全部通过。此前的 15 条错误（旧快照哈希不匹配、`github sync revalidation failed` 等）已随本轮忽略规则与豁免消除。
- 推送之后的 `verify`（工作区状态实测）：把 `github_sync.json` 更新为刚推送的提交并补 `HANDOFF.md` 说明后，`verify` 报 5 条 = 上面 1 条 + `evidence hash mismatch: HANDOFF.md` + `evidence hash mismatch: github_sync.json` + `handoff github_sync state mismatch` + `process Git state mismatch`。这 4 条是状态文件自引用滞后（提交无法包含自身哈希，账本只能在 push 后改写）造成的既有设计限制，不是新增缺陷；同一时刻 `validate_github_sync_state(..., verify_files=True, verify_git=True)` 返回空错误列表，脏文件只有 `HANDOFF.md` 与 `github_sync.json`，都在 `GITHUB_ALLOWED_DIRTY_FILES` 内，因此审计的 `github_sync` 项仍为 passed。
- 运营启动：使用本 PROJECT_STATE.md；总目标仍为 not_complete，不得据此宣称验收完成。
- 完成状态：继续保持 not_complete/blocked（真实语料、真实评测、真实任务闭环仍未证明）。

## 下一最小动作

- 忽略规则与生命周期豁免契约（已闭合，2026-12-03）：`github_sync` 与 `full_regression` 均为 passed；`tests/test_audit_objective_rounds.py::test_project_objective_round_ledger_is_valid` 通过，`rounds_failed == 1`；生命周期豁免用例由 4 个增至 9 个（`github_sync.json` 与 `.gitignore` 各自的漂移豁免且披露、文件缺失仍失败关闭、缺少登记哈希仍失败关闭，加精确固定集合断言与普通证据漂移仍拒绝）。
- 第 34 轮遗留的全量回归执行顺序依赖（76 个 ERROR）：2026-12-03 两次全量运行（17:07Z 审计内嵌 1731 passed / 8 skipped，以及此前的独立运行）均未复现，按“未复现但保留观察”处理，不删除历史失败证据。

1. 由用户确认 `loading`、`login`、`story_complete` 三个标签采用 add_class / map_to / exclude（objective_031 审计已完成，政策仍 pending_user_confirmation），这是 `HANDOFF.md` 记录的下一个最小动作。
2. 采集 `daily_training` 与 `sign_in` 目标的真实截图批次，推进 F-11 真实语料与 F-12 真实模型评测。
3. 复核 `objective_034_independent_reverify` 的证据哈希漂移，按只追加规则记录处置结论，不改写历史证据。
4. 若后续再改 `.gitignore` 或 `github_sync.json`，无需动 `objective_rounds.jsonl`：豁免已覆盖哈希漂移，但每次仍要确认 `state_artifact_drift` 披露条目与事实一致。

## 不得重复

- 不重做已完成的同类项目研究和版本踩坑复盘。
- 不重复搭建真实截图 intake、评测、数据集构建、preflight 和受控训练入口。
- 不用 fixture/mock 填充真实独立覆盖。
- 不在 learning-first 下发送真实键鼠输入。
- 不覆盖失败证据、历史报告或用户未提交工作。
- 不要把 `github_sync.json`、`.gitignore` 这类生命周期状态文件的内容哈希重新钉成必需证据；也不要用 `*token*` 这类无锚定子串通配写忽略规则（会静默吞掉源码文件名）。豁免只覆盖“哈希相等”，文件缺失或未登记哈希仍失败关闭。
- 不要为了清理 `git status` 而删除、移动或 `git clean` 本地产物；忽略只改变 git 可见性，处置方式由用户决定。
