# 第 36 轮：证据漂移可恢复性判定器与 objective_034 不可恢复结论

## 【本轮任务】

- 本轮假设：objective_034 的两处证据漂移（轮次报告哈希、门禁说明哈希）可以在不改写历史、不伪造证据的前提下修复。
- 最小功能：只读判定器 `scripts/audit_evidence_recoverability.py`，对账本登记的每一个哈希回答同一个问题——登记时的那份字节是否仍然可以获得。
- 使用的原始材料：真实账本 `data/reports/objective_rounds.jsonl`（35 轮）、真实 git 对象库、真实工作区文件。控制材料仅用于测试：在临时目录构造的真实 git 仓库。
- 成功判据：判定器对真实工作区给出确定性分类，且与另一条手工 git/编码探针的结论一致；五类结果在构造仓库中全部被预先写好的期望覆盖。
- 失败判据：分类不确定、与手工探针矛盾、或任一分类缺少测试覆盖。
- 独立验证机制：预先写好期望结果的确定性测试与负对照（第九节第 1、5 项）。真实工作区结论没有第三方复核，按第九节只能标记为"实现已运行，真实工作区结论未独立验证"。
- 要消除的不确定性：账本登记哈希对应的原始字节是否还能拿到。

本轮同时记录两项环境事实（observed）：`computer-use` 插件 v1.1.6 已安装并启用，但本会话未挂载任何 `computer_*` 主机工具（主机能力 `computer.use` 未接入）；因此本轮未使用任何桌面控制，也未发送任何键鼠输入，learning-first 边界保持不变。标签政策仍为 `pending_user_confirmation`：本轮问卷的三个答复均为 60 秒超时后系统自动选中，`explicitUserConfirmation=false`，不得当作用户授权，故未训练、未部署、未改写冻结报告。

## 【步骤1：编码实现】

- 技术选型：纯标准库 + `git` 子进程，只读；不引入新框架，因为要判断的事实完全由 git 对象库与文件字节决定。
- 最小基线方案：人工逐个 `git log` / `git show` + 哈希比对（本轮已实际执行，作为对照），再把同一判定固化为可复跑脚本。
- 依赖：不新增依赖。仅使用 Python 3.12 标准库与已安装的 git。
- 命令：

```powershell
python scripts/audit_evidence_recoverability.py --root D:/xiix --out data/reports/objective_rounds/objective_036_evidence_recoverability/evidence_recoverability.json
python -m pytest tests/test_audit_evidence_recoverability.py --basetemp=C:/Users/Administrator/AppData/Local/Temp/astralpilot_pytest_basetemp -q
```

- 预期结果：真实工作区 `drift_total` 不为 0 时退出码为 1；每个漂移绑定被分类为 `recoverable_from_git`、`recoverable_by_normalization`、`unrecoverable` 或 `missing_file`；`intact` 绑定不触发任何 git 调用。
- 外部成功判据：判定器输出可被 `git ls-files` / `git log` / `git show` / `git check-ignore` 的原始输出逐条复核；构造仓库中四类非 intact 结果与预先写好的期望一致。
- 外部失败判据：判定器把不可恢复判成可恢复（或反之）；或脚本修改了任何被登记的文件；或 `--out` 之外产生副作用。

## 【步骤2：运行验证】

- 实测：真实工作区扫描 35 轮、429 个哈希绑定，`drift_total=4`。其中 2 个为 `recoverable_from_git`（`github_sync.json`、`.gitignore`，即轮次审计显式豁免的生命周期状态文件），2 个为 `unrecoverable`：
  - `data/reports/handoff/round_summary_independent_reverify.md`：登记 `f90cc441…`，当前 `812cc462…`；该路径在 git 中只有一个修订 `16ee467b`，其 blob 哈希等于当前值，登记哈希从未出现在历史中。
  - `data/reports/objective_rounds/objective_034_independent_reverify/regression_gate_blocked.md`：登记 `b639536f…`，当前 `17357d9b…`；该目录被 `.gitignore:225` 整目录忽略，`tracked=False`、`ignored=True`，历史中不存在任何 blob。
  - 六种确定性字节变体（raw / lf / crlf / strip / strip+newline / utf8-bom）全部不等于登记哈希。
- 新增测试：12 项全绿（`new_tests.log`，退出码 0）。
- 全量回归：1759 passed / 8 skipped / 1 warning / 253.95s（`full_regression.log`，退出码 0）；第 35 轮基线为 1747 passed，多出的 12 项即本轮新增。
- 输入、输出文件及 SHA-256：
  - `scripts/audit_evidence_recoverability.py` `d8aecb65d6a75e72a030bf6824630889da941f3aa58ba7055360ed0dbc69e0cb`
  - `tests/test_audit_evidence_recoverability.py` `292512829a4f5cfd8582f088c06028342bc9278f2d4202caba852b395e3faf1a`
  - `evidence_recoverability.json` `8e9e703899d210ab64550cddae5820d444e09a48201c21200c903975705724d5`
  - `recoverability_run.log` `a57b025007fe84da1ab6458156ca55b60412d8b4c1171a7a9563d13815125036`（含 `exit_code=1`，登记为 expected_failure）
  - `manual_git_probe.log` `2365b2d7ea2280314d10aec136f51971ed54ab0b109169481febbbcb19979b01`
  - `new_tests.log` `27a02eca96489763b5512b51dc11a29dfc91a8220ec047e09e4be56d36d7570c`
  - `full_regression.log` `f615b464d598861c75b32652ebb38d161ec762666cf4184cccf807b1a660ba28`
- 独立验证：判定器结论与 `manual_git_probe.log` 记录的手工探针逐项一致。但该探针由同一实现者编写与执行，按第九节不构成独立验证；本轮真实工作区结论标记为 unverified（第三方）。构造仓库上的判定则由预先写好期望的测试独立固定。
- 换行可复现性（derived；未在干净克隆上实测，标记 unverified）：`git config core.autocrlf` 为 `true`，仓库不存在 `.gitattributes`。本轮脚本、测试、报告与证据在索引与工作区中均为 LF，因此当前工作区哈希一致；但在全新 Windows 克隆上，git 会把文本文件检出为 CRLF，而轮次审计按工作区字节计算 SHA-256，届时本轮以及历史上按 LF 登记哈希的轮次都会失配。这是证据契约层面的既有缺陷，本轮只记录，未擅自修改仓库级换行策略。
- 附带实测（本地、`data/reports/objective_round_audit*` 已被 .gitignore 忽略，未入库）：重跑 `scripts/audit_objective_completion.py`（未加 `--run-tests`）得到 `status=not_complete`、18 项中 10 passed / 6 failed / 1 blocked / 1 unverified；其中 `full_regression` 显示 unverified 仅因为该次调用没有重跑 pytest，本轮真实全量回归见上。

## 【步骤3：结果自评】

- 功能跑通：判定器在真实工作区与构造仓库上都给出确定性分类，退出码语义（0/1/2）符合设计。
- 稳定性：429 个绑定一次扫描完成；`intact` 绑定不触发 git 调用，只有 4 个漂移绑定进入历史检索，重复运行结果一致。
- 可复用性：脚本只读、参数化（`--root` / `--ledger` / `--round-id` / `--out`），可直接用于后续任何一轮的漂移定位。
- 错误闭环：本轮出现并修复了两处自身错误——PowerShell 向 `python -c` 传多行脚本时吞掉双引号导致 `SyntaxError`（改用单引号字面量）；审计器刷新产物落在白名单外导致同步校验报 `unexpected dirty files`（改名为被忽略前缀后复归 0 错误）。
- 本次运行实际出现的问题：上述两处；第 34 轮历史遗留的六节报告缺失（`sections_present=false`），本轮只做定位，未修复；以及 `core.autocrlf=true` 且无 `.gitattributes`，使按工作区字节登记的证据哈希无法在全新克隆上复现（见步骤2）。
- 本轮证据支持什么：objective_034 的两处漂移在当前工作区、git 历史与六种编码归一化下都不可恢复；因此任何"修复"都只能来自重写登记哈希或伪造内容，两者都被契约禁止。
- 本轮证据不支持什么：不支持"objective_034 可以被合法修复"；不支持完成审计的 6 项 failed 被本轮改变；不支持标签政策已获确认。
- 评分：8.5/10

## 【步骤4：修正迭代（未跑通则必填）】

- 本轮最小功能一次跑通，未发生方案淘汰；未淘汰任何既有路径。
- 实际修正两处：
  - 根因：`$py = @'...'@` here-string 中的双引号在 `python -c $py` 传参时被 PowerShell 剥离。修复：探针内全部改用单引号字面量，字节转义改用 `bytes([...])`，重跑后输出与判定器一致。
  - 根因：`audit_objective_completion.py --out` 会在同目录额外写出 `run.<name>.json`，该名称不在 `GITHUB_ALLOWED_DIRTY_FILES` 白名单内，导致 `validate_github_sync_state` 报 `unexpected dirty files`。修复：把该产物改名为被 `.gitignore:171` 忽略的 `objective_round_audit_completion_refresh.run.json`，未删除任何证据；复算同步校验为 0 错误。

## 【本轮最终结果】

- 本轮功能是否通过：通过。最小功能（证据漂移可恢复性判定器）已实现、已测试、已在真实工作区实测。
- 证据是否足以进入下一模块：足以支撑"objective_034 不可恢复"这一结论，并据此把修复方式收敛为用户裁决项；但真实工作区结论未获第三方独立复核。
- 保留、回退或淘汰方案：保留判定器；不淘汰任何路径；不回退第 35 轮产物。
- 下一轮最小验证目标（两项，均需用户裁决）：一是 objective_034 的处置方式——只追加处置结论（4 项完成审计检查将持续 failed），或扩展完成审计使其接受"已登记漂移 + 处置结论"。在此之前不得改写任何已哈希绑定的历史文件。二是换行策略：是否新增 `.gitattributes`（例如对 `scripts/`、`tests/`、`data/reports/` 固定 `eol=lf`），使证据哈希在干净克隆上可复现；本轮未擅自更改仓库级配置。
- 距离总目标仍缺少的材料、能力或权限：
  - `daily_training`、`sign_in` 真实独立语料（当前 6/8 覆盖），真实模型评测因此无法进行；
  - 三个缺口标签的用户确认（本轮未获确认）；
  - 四类真实任务闭环所需的真实输入授权（`real_input_authorized=False`）；
  - 电脑操控主机能力 `computer.use` 未在本会话挂载。
- 本轮 GitHub 同步状态：本轮按第十二节执行一次同步；实际结果以 `github_sync.json` 为准（提交前本文件无法预知 commit SHA）。`handoff.json` 与 `HANDOFF.md` 仍为第 35 轮重建版本且未提交，本轮未重建；下一轮需在推送后重建以免快照过期。
- 总目标状态：not_complete。
