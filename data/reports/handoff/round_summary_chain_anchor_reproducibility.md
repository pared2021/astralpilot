# 第 40 轮：审计链锚点的干净克隆可复现性预检（"证据可被独立推翻"的落点测量）

## 【本轮任务】

- 本轮假设：第 37 轮的干净克隆预检已覆盖"证据能否在干净克隆上复现"这个问题。
- 最小功能：只读预检器 `scripts/audit_chain_anchor_reproducibility.py`，对承载审计链自身的文件实测"干净克隆会写出什么字节"，并与工作区字节、交接快照登记值分别比对。覆盖四类锚点：14 个必需证据角色、5 个链状态文件、301 个源码树成员、178 个交接证据文件。
- 使用的原始材料：真实工作区、真实 git 对象库、真实 `.gitignore`、真实 `handoff.json`。控制材料仅用于测试：在临时目录构造并显式设置 `--local core.autocrlf` 的真实 git 仓库。
- 成功判据：每个候选文件得到可复核的根因分类；已跟踪路径永远有 HEAD 条目；源码树摘要算法与 `scripts/handoff.py` 的 `source_tree_hash` 逐字节一致；输出中不出现被忽略路径的清单。
- 失败判据：把"未提交修改"判成"换行漂移"；把已跟踪路径判成"克隆中缺失"；或公开被忽略目录的文件名清单。
- 独立验证机制：24 项确定性测试与负对照。真实工作区结论没有第三方复核，按第九节只能标记为 unverified。
- 要消除的不确定性：第 37 轮只测了账本绑定，从未测量审计链自身的锚点。如果锚点在干净克隆上取不到或字节不同，"证据可被独立推翻"就没有落点。

## 【步骤1：编码实现】

- 技术选型：纯标准库加 `git` 子进程，只读。检出字节必须由 `git cat-file --filters` 实测，不能用自造换行逻辑近似。
- 最小基线方案：手工 `git ls-files`、`git check-ignore -v`、`git cat-file --filters` 与复算 `source_tree_hash` 逐项比对（本轮已实际执行，作为对照），再把同一判定固化为可复跑脚本。
- 依赖：不新增依赖。仅使用 Python 3.12 标准库与已安装的 git。
- 命令：

```powershell
python scripts/audit_chain_anchor_reproducibility.py --root D:/xiix --handoff D:/xiix/handoff.json --summary-only --redact --out data/reports/objective_rounds/objective_040_chain_anchor_reproducibility/chain_anchor_reproducibility.json
python -m pytest tests/test_audit_chain_anchor_reproducibility.py --basetemp=C:/Users/Administrator/AppData/Local/Temp/astralpilot_pytest_basetemp -q
```

- 预期结果：退出码 0 表示审计链在干净克隆上可复现；1 表示存在阻塞项；2 表示关键材料不可读。
- 外部成功判据：分类可由 `git cat-file --filters HEAD:<path>`、`git -c core.autocrlf=false cat-file --filters HEAD:<path>`、`git diff --name-only HEAD` 与 `git check-ignore -v -- <path>` 的原始输出逐条复核；源码树摘要可由 `scripts/handoff.py` 的 `source_tree_hash` 复核。
- 外部失败判据：分类与上述命令的原始输出矛盾；`tracked_absent_in_clone` 非 0；或输出中出现被忽略路径。

## 【步骤2：运行验证】

- 实测（两次运行聚合完全一致，耗时 33.37 秒 + 33.58 秒）：654 个已跟踪文件、729 个候选文件。
  - reproducible 235
  - eol_drift 411
  - uncommitted_change 4
  - content_drift 4
  - missing_in_worktree 0
  - ignored_absent_in_clone 73
  - untracked_absent_in_clone 2
  - tracked_absent_in_clone 0（不变量成立）
- 源码树：工作区遍历 303 个、HEAD 中 301 个、交接快照登记 301 个。登记值 `98ee9f64b38733a191e3afbb09b3350e2c02bf53a98921798edda21200c7aab9`，按 HEAD 成员用工作区字节重算得到同一值（`worktree_matches_recorded=true`，证明本轮对 `source_tree_hash` 的复刻逐字节正确）；按检出字节重算得到 `6f1fda0ef84c1557bd278ab575affa911f2caf8c902fefd7a5a962e958f43e16`，与登记值不同。301 个成员中 273 个不可复现。
- 14 个必需证据角色中 **0 个**可复现：4 个被忽略规则挡住（`objective_round_audit` 由 `.gitignore:171`、`historical_iteration_manifest` 由 `.gitignore:170`、`real_nn_pilot_report` 与 `real_nn_pilot_log` 由 `.gitignore:182`），9 个为 eol_drift，1 个为未提交修改（`github_sync.json`）。
- 178 个交接证据文件中，只有 20 个登记哈希能在干净克隆上匹配；158 个失配，其中 73 个在克隆中根本不存在。
- 5 个链状态文件全部不可复现：账本为 eol_drift；`handoff.json`、`HANDOFF.md`、`github_sync.json`、`data/reports/handoff/validation.json` 均为未提交修改。
- 4 个 content_drift 是任何换行策略都修不好的混合换行文件：`data/reports/handoff/github_preflight_20261130.log`，以及第 36 轮的 `full_regression.log`、`new_tests.log`、`recoverability_run.log`。其中 `github_preflight_20261130.log` 不是任何轮次的绑定对象，因此第 37 轮没有覆盖它，是本轮新发现。
- 阻塞项 404 条；脱敏后 333 条。`chain_reproducible_on_clean_clone=false`。
- 脱敏自检：输出 466 条路径中仅 4 条非已跟踪，且都是 `scripts/handoff.py` 中公开声明的必需角色路径；email、长数字串、凭据关键字命中均为 0，identity_keyword 的 7 处命中在剔除 guide 后为 0（guide 含 uid 子串）。
- 新增测试：24 项全绿（`new_tests.log`，退出码 0）。
- 全量回归：1837 passed / 8 skipped / 1 warning / 261.76s（`full_regression.log`，退出码 0）；第 39 轮基线为 1813 passed，多出的 24 项即本轮新增。
- 输入、输出文件及 SHA-256：
  - `scripts/audit_chain_anchor_reproducibility.py` `ef30a5da153e433fc94a365deb3950f64f6055bc5d6874c008d46ec4136cd5e0`
  - `tests/test_audit_chain_anchor_reproducibility.py` `fdca1b57f37b2d7b804acf061f3f1f4d365df1b0fe73eb46d1ceeb37961ec2f1`
  - `chain_anchor_reproducibility.json`（脱敏）`2989cce89ceff460fbccb95ca5a9264c36d97dcc9c096bf496eef5a575fa9b35`
  - `run.log` `94861aaf0bb70211526d3863a2b1d0f0499af2e523b01e978bed70da9906cf22`（含 `exit_code=1`，登记为 expected_failure）
  - `new_tests.log` `c19f095dbf18d45f0fd18484f29c331d17f2eb21c31c05ea3938a6d6045b2dba`
  - `full_regression.log` `df0efd60964cb316383ca616f7c6ab3675db6cdb9798f6e6d27b4c466b4e4149`
  - 本地完整输出 `data/reports/objective_round_audit_chain_anchor_full.json` `cda4b802d1e40375f615b6e582d1c5b24b7614a807dcd55b9039a56bc31cbbd2`，386,517 字节，位于已忽略路径，不入库。
- 独立验证：判定结论与手工 git 命令一致，但由同一实现者编写执行，不构成独立验证；真实工作区结论标记为 unverified（第三方）。构造仓库上的七类分类、脱敏、排除与摘要算法由预先写好期望的 24 项测试独立固定。
- 本轮证据自身的换行一致性：脚本、测试、两个 JSON 与三个日志的裸 LF 计数均为 0。

## 【步骤3：结果自评】

- 功能跑通：七类根因分类在真实工作区与构造仓库上都给出确定性结果；`tracked_absent_in_clone=0` 与 `worktree_matches_recorded=true` 两个自校验成立。
- 稳定性：729 个候选文件，每个一次 stat 加一至两次 `git cat-file --filters`，单次 33.4 秒完成。
- 可复用性：脚本只读、参数化（handoff、all-findings、redact、summary-only），可在任何交接重建或换行策略变更后复跑以对比。
- 错误闭环：本轮登记并更正三处：
  - 对第 39 轮报告的只追加更正（observed）：第 39 轮报告未披露其证据目录中的完整输出被脱敏版覆盖。原位于 `data/reports/objective_rounds/objective_039_intake_readiness/intake_readiness.json` 的完整输出已被脱敏版取代；完整明细保存在已忽略路径 `data/reports/objective_round_audit_intake_readiness_full.json`（`e4a384397f122dffb1b9f4700e36053efc08116c8d28b3eef09c49c718ec3838`，3,985,424 字节）。第 39 轮报告哈希已被账本绑定，不得改写，故在此登记。
  - 第 39 轮的干净克隆结论（其 7 个绑定可复现）此前只存在于会话与一个被忽略文件中，未被任何轮次绑定；本轮的 654 文件测量已把这批文件包含在内。
  - 对上一轮口头结论的更正：曾据"域名属公共邮箱服务商且本地部分不像占位符"断言那 7 处 email 不是测试夹具。该推断不成立——公共邮箱服务商加非占位符本地部分也可能是项目联系地址；且所用的服务商白名单是手写的、未提交。本轮不下"不是测试夹具"的结论，该复核也未被任何轮次绑定。
- 本次运行实际出现的问题：三轮修正，均由本轮测试或自检抓出（见步骤4）。
- 本轮证据支持什么：审计链在干净克隆上不可复现。14 个必需角色 0 个可复现，178 个交接证据只有 20 个登记哈希能匹配，源码树摘要在克隆上重算为另一个值，5 个链状态文件全部不可复现，654 个已跟踪文件中 411 个为 eol_drift。
- 本轮证据不支持什么：不支持"审计链已被破坏"——本地 `handoff verify` 仍然通过（除已知的 objective_034 漂移），不可复现只发生在跨机器的干净克隆上；不支持"固定 eol=lf 即可修复"——第 38 轮已测出它会打破全部 19 个现有可复现绑定，且本轮的 4 个 content_drift 与 4 个未提交修改、73 个被忽略文件不是换行策略能解决的。
- 评分：8.5/10

## 【步骤4：修正迭代（未跑通则必填）】

- 本轮最小功能最终跑通；未淘汰任何既有路径。三处修正均由本轮新增测试或自检抓出：
  - 根因一：源码树摘要最初按工作区遍历结果计算，而本轮新增的两个未提交文件使成员数从 301 变为 303，导致 `clean_clone_sha256` 为 `None`，掩盖了真实结论。
  - 修复一：改为按 HEAD 成员计算，并单独报告 `absent_in_head_members`；同时保留 `worktree_matches_recorded` 作为算法复刻自检。修正后得到确定的 `clean_clone_sha256=6f1fda0e…`。
  - 根因二：默认输出会列出被忽略路径的清单，与第 39 轮确立的"不公开被忽略文件名清单"原则冲突；实测完整输出含 73 条被忽略路径。
  - 修复二：新增 `--redact`，只保留已跟踪路径与 `scripts/handoff.py` 公开声明的必需角色路径，其余只给计数；自检确认输出中不含 `iteration203_peer_evolution` 与 `real_mail_capture`。
  - 根因三：`run.log` 因逐条打印阻塞项而达到 88 KB，且完整那次运行会把 73 条被忽略路径写进日志。
  - 修复三：新增 `--summary-only`，明细只留在 JSON；`run.log` 降到 6,655 字节，只含聚合与 14 条公开角色行。
- 未修正且不打算在本轮修正：4 个 content_drift 混合换行文件、73 个被忽略的交接证据、4 个未提交修改的链状态文件。它们的处置都属于第 38 轮登记的换行策略与入库策略待裁决项，且 `.gitignore` 与账本都已被绑定，修改会破坏既有轮次。

## 【本轮最终结果】

- 本轮功能是否通过：通过。最小功能（审计链锚点的干净克隆可复现性预检，含脱敏与摘要模式）已实现、已测试、已在真实工作区实测。
- 证据是否足以进入下一模块：足以把"证据可被独立推翻"从口头承诺变成可测量命题，并给出首个否定结论——当前审计链在干净克隆上不可复现；但真实工作区结论未获第三方独立复核，且修复方向仍需用户裁决。
- 保留、回退或淘汰方案：保留预检器与其脱敏模式；不淘汰任何路径；不回退第 35 至 39 轮产物。
- 下一轮最小验证目标（均需用户裁决，本轮不擅自执行）：
  - 换行策略：411 个 eol_drift 与 4 个 content_drift 的处置。第 38 轮已测出固定 eol=lf 会打破全部 19 个现有可复现绑定；本轮补充了它同时会让 411 个文件转为可复现。是否接受这一取舍需你裁决。
  - 四个被忽略的必需证据角色：`objective_round_audit`、`historical_iteration_manifest`、`real_nn_pilot_report`、`real_nn_pilot_log`。它们是 `handoff verify` 的硬性要求，却被 `.gitignore` 挡住，干净克隆必然缺件。是否改为入库需你裁决，因为修改 `.gitignore` 会改变第 32 轮绑定的哈希。
  - 四个未提交修改的链状态文件：`handoff.json`、`HANDOFF.md`、`github_sync.json`、`data/reports/handoff/validation.json`。当前"保持未提交以维持 HEAD 与账本一致"的做法，代价是干净克隆拿到的是旧版本。是否改变这一做法需你裁决。
- 距离总目标仍缺少的材料、能力或权限：`daily_training`、`sign_in` 真实独立语料（当前 6/8），真实模型评测无法进行；三个缺口标签的用户确认；四类真实任务闭环所需的真实输入授权（`real_input_authorized=False`）；电脑操控主机能力 `computer.use` 仍未在本会话挂载，已连续六轮。
- 本轮 GitHub 同步状态：本轮按第十二节执行一次同步；实际结果以 `github_sync.json` 为准（提交前本文件无法预知 commit SHA）。
- 总目标状态：not_complete。
