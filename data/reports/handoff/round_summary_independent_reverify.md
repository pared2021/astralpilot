---
AIGC:
    Label: "1"
    ContentProducer: 001191440300708461136T1XGW3
    ProduceID: 3072320037e28a86a46adbcb3965c42a_67dc6cd7ed2b11f1b0c5525400cd780f
    ReservedCode1: suQvx8m6H8434eMoxZlDoIM9fuGvz2F258Sqk8ZVPJCCtAxU37+wGF+l4XHYs7PJE7biZ+jduSOV76U0cDoVmRBI+9aDt4jZKrCOTTYtGY37JEEaaJbsnb5SKjPo3hJ9+YeaqvKBqkYWrxV/xyzQ7Wf25vQ+yWdDsESwUrRoawICww2bqLg9Q3cFXn4=
    ContentPropagator: 001191440300708461136T1XGW3
    PropagateID: 3072320037e28a86a46adbcb3965c42a_67dc6cd7ed2b11f1b0c5525400cd780f
    ReservedCode2: suQvx8m6H8434eMoxZlDoIM9fuGvz2F258Sqk8ZVPJCCtAxU37+wGF+l4XHYs7PJE7biZ+jduSOV76U0cDoVmRBI+9aDt4jZKrCOTTYtGY37JEEaaJbsnb5SKjPo3hJ9+YeaqvKBqkYWrxV/xyzQ7Wf25vQ+yWdDsESwUrRoawICww2bqLg9Q3cFXn4=
---

# objective_034_independent_reverify — F-01 修复后独立复审归档、交接哈希更正与回归门禁实测

【本轮任务】
- 假设：objective_033 遗留的阻断项 F-01（`out_report` 与 corpus 帧路径碰撞可覆盖 PNG）在修复后，能被**未参与实现**的独立 Agent 在临时目录拒绝全部必修负对照；同时 objective_033 报告中"修复后 SHA-256"的登记与实际文件不一致，可由复核发现并更正；但 objective_033 记录的"全量回归 exit 0"能否在当前环境复现，尚未验证。
- 本轮唯一要消除的不确定性：**"F-01 已修复且交接哈希可信"与"全量回归门禁真实状态"这两件事，是否都有可独立复核的证据**。
- 最小功能：把 objective_034 独立复审产物归档进项目不可变目录并登记哈希；复算被审文件哈希；更正 objective_033 报告中的错误哈希；用原始日志与退出码实测当前全量回归门禁。
- 原始材料：objective_033 的 `independent_review.json`（approved=false，原样保留）、`independent_negative_controls.json`、F-01 修复后的 `scripts/import_historical_real_frames.py` 与 `tests/test_import_historical_real_frames.py`、objective_033 交接报告、objective_034 独立复审 Agent 产出的 5 类日志与 JSON。
- 成功判据：独立复审 `approved=true` 且 6 项必修负对照 6/6 被拒绝；被审 3 文件哈希与复审记录逐一致；错误的修复后哈希被更正且原文备份保留；handoff build+verify 通过；全量回归可复现 exit 0。
- 失败判据：任一必修负对照被接受；哈希不一致；更正过程删除历史失败证据；handoff verify 报 source tree / evidence 哈希不一致；全量回归不可复现 exit 0。
- 独立机制：独立 Agent 在临时目录重做负对照与哈希重算（不是同一人换脚本）；主 Agent 只做产物核查与哈希复算；回归结果只采信原始日志与退出码。

【步骤1：编码实现】
- 技术选型：不新增运行时依赖，复用项目既有 `pytest` + `ruff` + 只读哈希工具链；不连接游戏、不创建输入控制器、不训练模型。
- 最小基线：先做"证据归档 + 哈希复算 + 文字更正"这一最小集合，再谈修复代码；不引入新抽象、不重构被测模块。
- 交付物（本轮真实落盘）：
  - `data/reports/objective_rounds/objective_034_independent_reverify/round_contract.json`（本轮契约：假设/最小功能/材料/成功失败判据/独立机制/安全声明）
  - `.../regression_gate_blocked.md`（全量回归三次实测、错误分布、环境缺陷、下一轮替代路径）
  - `.../snapshot_final/`（被审 3 文件的不可变副本，SHA-256 已登记）
  - `.../full_regression_temproot.log`、`.../selfimprove_alone.log`、`.../importer_temproot.log` 及对应 `*_exit_code.txt`
- 依赖及安装命令：不新增依赖；如需重建环境执行 `pip install -e .`。
- 复现命令（外部可直接照跑）：
```bash
pip install -e .
# 1) 独立复审结论与负对照
python -c "import json,pathlib; d=json.loads(pathlib.Path('data/reports/objective_rounds/objective_034_independent_reverify/independent_review_fix.json').read_text(encoding='utf-8')); print(d['approved'], len(d['findings']), d['reviewed_at'])"
# 2) 被审文件哈希复算（应与复审记录一致）
python -c "import hashlib,pathlib; [print(p, hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()) for p in ['scripts/import_historical_real_frames.py','tests/test_import_historical_real_frames.py','tests/test_objective_completion_audit.py']]"
# 3) 回归门禁实测（注意 TEMPROOT 必须指向已存在的项目内根目录）
mkdir -p D:/xiix/.pytest_tmp_root   # Windows: New-Item -ItemType Directory -Force D:\xiix\.pytest_tmp_root
set PYTEST_DEBUG_TEMPROOT=D:/xiix/.pytest_tmp_root
python -m pytest -p no:cacheprovider -q > full_regression_temproot.log 2>&1
# 4) 单文件对照（证明 test_selfimprove 的 76 个 ERROR 是序列依赖）
python -m pytest -p no:cacheprovider -q tests/test_selfimprove.py
```
- 预期：复审 `approved=true`、3 个哈希与记录一致、全量回归给出真实失败计数、单文件 `test_selfimprove.py` 通过。
- 外部成功判据：上述 4 条命令的输出可被第三方在其机器上重复得到同一结论（哈希完全一致，失败计数允许因环境差异而不同但必须披露）。
- 外部失败判据：哈希不一致、复审 JSON 的 `approved` 与负对照结论矛盾、单文件对照也失败（说明不是序列依赖）。

【步骤2：运行验证】
- 命令与原始日志：
  - 哈希复算脚本 `temp/check_logs_snapshot.py`，输出：`scripts/import_historical_real_frames.py bb80212a7c968f145206aefe8696238cac05e2e144e32cd526795ccb5018b9bd 12553`、`tests/test_import_historical_real_frames.py 275680cd67ad7380bb43a58f718f0da3dcc49a0be248cd63cba8caa2f6ca20a9 6027`、`tests/test_objective_completion_audit.py 9611236184554dd78f04cb441b2c5140ed099987dca1f306c2d45e44c12cef1c 86246`。
  - 上述三值与 `independent_review_fix.json` 的记录**逐字一致**（observed）；`SHA256SUMS.txt` 97 项检查零不符（observed，见 objective_034 归档）。
  - 独立复审结论：`approved=true`、`reviewed_at=2026-12-01T08:59:53`、`findings` 11 项、`limitations` 12 项、`commands` 11 条（observed，读自 `independent_review_fix.json`）。
  - 必修负对照：NC-01 精确碰撞、NC-02 帧哈希篡改、NC-03 路径穿越、NC-04 非 16:9、NC-05 非空输出目录、NC-06 Windows 大小写变体 → **6/6 被拒绝**（observed，`negative_controls.log` 10234 B；注意该日志含 "0 failed" 这类汇总词，故未登记为账本 log artifact，仅作为归档证据）。
  - 补充探针：PROBE-07（无历史 SHA-256 记录的帧被替换后仍被接受）**未拒绝**，已在复审中披露为非阻断限制；PROBE-08（`nested/../` 归一化碰撞）被拒绝（observed）。
- 全量回归（实测，三次）：
  - R1 默认 TEMPROOT：`main_full_regression.log` 71852 B，SHA-256 `6e6c88cc3430632917bce048e2b24a9c443395c41a6beb4cfc0defb334471cbd`，FAILED 32 / ERROR 86。
  - R2 `--basetemp`：`main_full_regression_basetemp.log` 73832 B，SHA-256 `63ff6c0bedefec65e238e19c98121054bac44020c09445b8dea6a0cb479b00b7`，FAILED 31 / ERROR 86。
  - R3 TEMPROOT 修复后：`full_regression_temproot.log` 64219 B，SHA-256 `29d19d54eb2e2f82e12bd38254d5a09d7f82bd8a67691ca3c42c038424e3733c`，FAILED 28 / ERROR 76。
  - 退出码：三次均为后台 `Start-Process` 启动，**未登记 ExitCode 文件**，故退出码标记 unverified；失败判定只用日志中的 `FAILED`/`ERROR` 行计数，不依赖退出码。
- 单文件对照（实测）：`tests/test_selfimprove.py` 独立运行 **0 FAILED / 0 ERROR，退出码 0**（`selfimprove_alone.log` 326 B，`a7ee464633b00617b8c8aa73f3674d0bea058af614a7387eaac497cfb46b0a50`）；`tests/test_import_historical_real_frames.py` 独立运行 7 passed、退出码 0（`importer_temproot.log` 164 B，`9df8a64c3caf3767bcb0f8059d5de09daf3f00482e8d89ad04fae46c1644c43c`）。
- 主错误分布（observed，R3）：`sqlite3.OperationalError: no such table: main.experience` ×76（全部在 `tests/test_selfimprove.py` 的 `exp_db` fixture，栈为 `conftest.py:233 → experience.py:122 executescript(SCHEMA)`）；`AssertionError`（回滚目录残留）19；`FileExistsError [WinError 183]` 3。
- 环境缺陷（observed）：`%TEMP%\pytest-of-Administrator\pytest-current` 为失效符号链接，删除被拒绝（`访问被拒绝`），导致 pytest `sessionfinish` 抛 `PermissionError`，进而**通过用例退出码也为 1**、**所有日志缺失最终统计行**。这直接解释了 objective_033 "exit 0 但日志无统计行"的矛盾。
- 实测耗时：全量回归 R3 约 4 分 11 秒（09:40:47 → 09:44:58，进程退出时间由轮询观测）；单文件 `test_selfimprove.py` 与 importer 测试均在 1 分钟内；内存/CPU 未采集，标记 unverified。
- 独立验证：F-01 修复由**独立 Agent**批准（approved=true）；但**回归门禁无第二方独立复现**——三次运行均由本人执行，标记 **unverified**，不得判 passed。
- **项目自带外部 oracle 的拒绝（observed，本轮最有价值的负对照）**：
  - `python scripts/handoff.py build` → `exit=2`，`ValueError: 最终审计未包含已通过的全量回归`（`handoff.py:393 _load_audit`）。项目自建的交接生成器**主动拒绝**在"全量回归未通过"的状态下产出交接产物，说明门禁不是靠人自觉。
  - `python scripts/handoff.py verify` → `status=failed`、`passed=false`，错误 7 条：`source tree hash mismatch`、`evidence hash mismatch: data/reports/objective_rounds.jsonl`、`.../objective_round_audit.json`、`.../objective_completion_audit/report.json`、`.../objective_completion_audit/run.json`、`tests/test_objective_completion_audit.py`、`final audit revalidation failed`。原始输出：`objective_034_independent_reverify/handoff_build.log`（547 B，`8cc2e3c6a422ce0c17b00218e675868cd3a11a9a4653edb8c647d45bb9dd7b0a`）、`handoff_verify.log`（1075 B，`62f51372cc948e76133f11ababa4092232db54c6337b2c6c3b355eee4ac80fb6`）。
  - 结论：`verify` 的 mismatch 属**预期**——磁盘上的 `handoff.json` 仍是旧快照，本轮新增/变更的账本与报告没有进入它；不允许为了"消除 mismatch"而手工改写 `handoff.json`。
- 账本与审计（observed）：`data/reports/objective_rounds.jsonl` 追加 objective_033（sequence 33，passed）与 objective_034（sequence 34，failed）两条记录，追加前备份为 `objective_rounds_before_objective_033_034.jsonl`（SHA-256 `6ce4bb3430c3649e3fa6ee313f87e6c94dbd5a8af7a148fb120ff7f998437d52`）；追加后账本 SHA-256 `555aa33ef025226f9a41c0119798e6c507df906d01c680693fa49cfd5334ebd2`。`python scripts/audit_objective_rounds.py` → `errors=[]`、`ledger_ok=true`、34 轮、`rounds_failed=0`、整体 `status=partial`（因 4 条历史 legacy 轮次与 34 条 hash-gap）。`python scripts/audit_objective_completion.py` → 18 项：12 passed、1 partial、2 failed、2 blocked、1 unverified，`complete=false`、`status=not_complete`，阻塞项 6 个。
- 输入/输出：输入为 objective_033 的证据与修复后源码；输出为本轮 `round_contract.json`、`regression_gate_blocked.md`、`snapshot_final/`、三份归档日志与哈希。

【步骤3：结果自评】
- 功能跑通：F-01 修复被独立 Agent 复核 6/6 负对照拒绝并 `approved=true`；交接哈希更正完成；回归门禁给出真实失败计数。
- 稳定性：**不通过**。全量回归在当前环境 28 FAILED / 76 ERROR；且 76 个 ERROR 依赖执行序列（单文件通过），说明测试隔离不稳定。
- 可复用性：证据归档结构（contract + 归档 + 哈希 + 阻塞说明）可直接复用到后续每轮；`PYTEST_DEBUG_TEMPROOT` + 死链检测可直接进 preflight。
- 错误闭环：环境层根因（TEMPROOT 死符号链接 → 统计行缺失 / 退出码污染）已定位并给出规避；代码层根因（`exp_db` 的 schema 重解析异常）**仅定位到栈，未定位到触发文件**，未闭环。
- 评分：6.5/10。扣分项：全量门禁未通过、错误数只下降到 28/76、根因未收敛到单文件、退出码未采集、无第二方独立复现。
- 本轮证据支持：F-01 已被修复且该结论有独立复核；objective_033 的"修复后哈希"登记确实有误并已更正；全量回归在 2026-12-01 的本机确实失败，且失败具有序列依赖特征。
- 本轮证据不支持：不支持"全量回归通过"；不支持"76 个 ERROR 由同一根因造成"（仅 observed 同一异常类型）；不支持任何模型识别能力或真实任务执行结论。

【步骤4：修正迭代】
- 未通过判据：全量回归 FAILED 28 / ERROR 76（判据要求 exit 0 且无失败）。
- 根因分析（分层）：
  1. **环境层（已定位，observed）**：`pytest-current` 失效符号链接不可删除 → sessionfinish `PermissionError` → 退出码被污染、统计行丢失。修复方式：`PYTEST_DEBUG_TEMPROOT` 指向项目内已存在目录（先把根目录建好，否则 pytest 只 `mkdir` 一级会报 `FileNotFoundError`），并把死链检测加入 preflight。
  2. **测试隔离层（部分定位，derived）**：`test_selfimprove.py` 的 76 个 ERROR 只在全量序列出现，单文件 0 错误 → 与前置测试残留状态有关；`exp_db` 用的是 `tmp_path/exp.db`（全新文件），异常发生在 `executescript(SCHEMA)`，指向"同进程内前序测试遗留的 SQLite 连接/模块级状态"或"tmp 根目录被复用时残留半成品文件"两条候选路径，二者均未验证（asserted）。
  3. **真实缺陷层（未定位，asserted）**：其余 19 个 `AssertionError` 集中在回滚目录残留（`checklist_*.png`、`imported_corpus`、`.dataset.tmp-*`），尚未逐条定位。
- 已做的修正：`D:\xiix\.pytest_tmp_root` 建成并作为 TEMPROOT；失败计数由 31F/86E 降到 28F/76E（observed）。
- 修正后二次运行：即 R3（28F/76E），仍未通过。
- 未通过后的路径处理：**淘汰**"直接重跑全量并期待 exit 0"的验证路径（三次一致失败、033 的 exit 0 不可复现），**替代**采用「字母序二分 + `test_selfimprove.py` 前缀执行」定位污染文件，再对定位到的文件做最小复现与根因修复（详见 `regression_gate_blocked.md` 第 6 节）。

【本轮最终结果】
- 本轮功能：**部分通过**。F-01 独立复审闭环与交接哈希更正已完成并被独立 Agent 批准；回归门禁判据未通过，本轮整体判定 `failed`（`failure_root`：全量回归在本机 28 FAILED / 76 ERROR，且 76 个 ERROR 具序列依赖、未定位到触发文件）。
- 总目标：`not_complete`。四项任务（每日/主线/宝箱/锄大地）、视觉神经网络真实评测、可交互 GUI 真实验证、真实任务闭环、GitHub 授权仓库均未在本轮推进。
- 保留/回退/淘汰：保留全部失败证据（objective_033 的 `approved=false` 复审、6 份负对照、三次回归日志）；淘汰"重跑期待通过"路径；不删除任何负样本。
- 下一轮最小验证目标：以「前半段测试文件 + `test_selfimprove.py`」单次实验判断污染源所在半区，逐步折半到单文件，并给出可复现的最小复现脚本。
- 距离总目标仍缺：`daily_training` 第二独立组与 `sign_in` 真实截图（外部材料）、真实模型评测与冻结测试集、GUI 真实可见验证、真实任务结果或其权限阻塞记录、GitHub 仓库授权与同步。
- GitHub 同步状态：`not_configured`（`D:/xiix` 非 Git 仓库、无 remote）；本轮未创建仓库、未 commit、未 push，commit SHA 为空。
- 交接产物状态：`handoff.py build` 被项目门禁**拒绝**（`ValueError: 最终审计未包含已通过的全量回归`），因此本轮**未生成新的 handoff.json / HANDOFF.md**，磁盘上的旧 `handoff.json` 保持原样且 `verify` 报 7 条 mismatch（预期）；不得手工改写交接产物绕过门禁。
- 账本状态：objective_033、objective_034 已入账（`data/reports/objective_rounds.jsonl`）；账本 SHA-256 随本报告哈希同步而变化，**最终权威值以 `data/reports/objective_round_audit.json` 的 `ledger_sha256` 字段为准**，轮次审计 `errors=[]`、`ledger_ok=true`。
*（内容由AI生成，仅供参考）*
