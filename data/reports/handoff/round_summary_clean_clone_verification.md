# 第 41 轮报告：审计链的干净克隆直接验证（把第 40 轮的推导变成直接证据）

## 【本轮任务】

本轮唯一要验证的功能：一个只读的干净克隆直接验证器——真实克隆当前仓库，在克隆内用**克隆自带的已提交代码**运行交接校验与轮次审计，在工作区用同样的命令跑一遍作为基线，比较两侧阻塞项，并输出脱敏结论。

第四节要求的每轮一句话登记：

- 本轮假设：第 40 轮"审计链在干净克隆上不可复现"是由逐文件字节比对推导出来的；若改用真实克隆加项目自己的校验器直接测量，应得到同一结论，并且能区分"结构性不可移植"与"内容漂移"。
- 最小功能：`scripts/audit_clean_clone_verification.py`（只读，只在临时目录写文件）与 `tests/test_audit_clean_clone_verification.py`。
- 原始材料：当前仓库 HEAD 7c5272bbd215034e63df47dde8fb6b8be4015f61 的真实 git 克隆；仓库自带的 `scripts/handoff.py` 与 `scripts/audit_objective_rounds.py`；工作区 `handoff.json`。
- 成功判据：克隆成功（exit 0）；两侧校验器输出均可解析；报告给出 `new_blocker_kinds` 与脱敏计数；40 项新测试全绿。
- 失败判据：克隆失败；任一侧校验器输出不可解析；报告泄漏未跟踪路径 token；脚本向被审计仓库写入任何文件。
- 独立验证：由 git 自己 materialize 文件、由项目自己的校验器报错、测试内独立复刻源码树摘要算法。本轮实测由同一 Agent 执行，无第三方复核，因此实测结论标记 unverified。

## 【步骤1：编码实现】

技术选型及理由：Python 3.12 标准库 + subprocess 调用 `git clone --no-hardlinks` 与仓库自带校验器 CLI；理由是让 git 与项目自己的代码产生结论，而不是复用第 40 轮的分类逻辑，从而构成对第 40 轮的独立复核。

最小基线方案：不引入任何新模型或新判定，只运行仓库已有的 `handoff.py verify` 与 `audit_objective_rounds.py`，并把工作区同命令结果作为基线；`new_blocker_kinds` 只保留克隆侧新出现的阻塞类别。

依赖：不新增依赖。仅使用标准库 argparse、json、re、subprocess、tempfile、hashlib 与仓库既有脚本，无需 pip install。

完整可运行代码（入口节选；完整文件见 scripts/audit_clean_clone_verification.py，SHA-256 见步骤2）：

```python
def verify(root, scratch, handoff_path, redact=False):
    clone = scratch / "clone"
    clone_info = _clone(root, clone)
    if clone_info["exit_code"] != 0 or not clone.is_dir():
        raise OSError(f"clone failed: {clone_info['stderr']}")

    clone_side = _side("clone", clone, clone / "handoff.json", scratch)
    worktree_side = _side("worktree", root, handoff_path, scratch)

    clone_kinds = {item["kind"] for item in clone_side["blockers"]}
    worktree_kinds = {item["kind"] for item in worktree_side["blockers"]}
    new_blocker_kinds = sorted(clone_kinds - worktree_kinds)

    report = {
        "clean_clone_verified": not clone_side["blockers"],
        "clone_introduced_new_blockers": bool(new_blocker_kinds),
        "new_blocker_kinds": new_blocker_kinds,
    }
    return report
```

命令（示例参数）：

```
python D:\xiix\scripts\audit_clean_clone_verification.py --root D:/xiix --handoff D:/xiix/handoff.json --redact --out D:/xiix/data/reports/objective_rounds/objective_041_clean_clone_verification/clean_clone_verification.json
```

预期运行结果：打印 `clone_exit_code`、两侧必需角色缺失数、两侧源码树摘要与登记值、两侧校验器状态与错误分类计数、`new_blocker_kinds`、`clean_clone_verified` 与 `redacted_tokens`；退出码 0 表示克隆未引入工作区没有的阻塞项，1 表示引入了，2 表示克隆或关键步骤失败。

外部成功判据：克隆 exit 0；两侧 `handoff verify` 与轮次审计输出均为可解析 JSON；输出报告中不含既未跟踪也不属于 `REQUIRED_EVIDENCE_ROLES` 的路径 token；40 项新测试全绿。

外部失败判据：`git clone` 非 0；任一侧校验器输出不可解析；报告出现未脱敏的未跟踪路径；测量前后 `git status --porcelain` 发生变化（脚本不得写被审计仓库）。

## 【步骤2：运行验证】

运行命令和操作步骤：见步骤1 的命令；摘要日志为 `data/reports/objective_rounds/objective_041_clean_clone_verification/run.log`。

完整终端输出或原始日志路径：`run.log`（脱敏摘要）、`clean_clone_verification.json`（完整报告）、`new_tests.log`、`full_regression.log`；两侧校验器的完整原始报告保留在临时目录 C:\Users\ADMINI~1\AppData\Local\Temp\astralpilot_clean_clone__s9fp5ni（clone_handoff_verify.json、clone_round_audit.json、worktree_handoff_verify.json、worktree_round_audit.json）。该临时目录未删除。账本追加后的全量回归共两次，均不进入账本绑定（与第 40 轮一致）：`post_append_full_regression.log` 为首次运行，出现 1 项失败并作为失败证据原样保留；`post_append_full_regression_final.log` 为本报告与账本定稿后的最终运行。失败详情见步骤4 根因四。

输入、输出文件及 SHA-256：

- 输入：仓库 HEAD 7c5272bbd215034e63df47dde8fb6b8be4015f61；工作区 `handoff.json`（未提交）。
- 输出：
  - scripts/audit_clean_clone_verification.py bytes=20496 crlf=501 bare_lf=0 sha256=e6e760bc5a2b93247eaabded237e6065ca58a168790b07b0c5d6ab14923205b2
  - tests/test_audit_clean_clone_verification.py bytes=18493 crlf=475 bare_lf=0 sha256=67e7fe7b06a7349b67f954aab44ad4a11525ce29673ab311f31ff4a1c949eef1
  - data/reports/objective_rounds/objective_041_clean_clone_verification/clean_clone_verification.json bytes=21239 crlf=562 bare_lf=0 sha256=3686e8aff0db4e4133a25546d5f8f15a4411087cc30a42b751d42d036f009aa7
  - data/reports/objective_rounds/objective_041_clean_clone_verification/run.log bytes=2829 crlf=49 bare_lf=0 sha256=866f914a2ede8a4ec67fb4e3a8a6d38ae3d97e25a2e92b4db8197a88a4c51d71（含 exit_code=1，账本登记 expected_failure: true）
  - data/reports/objective_rounds/objective_041_clean_clone_verification/new_tests.log bytes=364 crlf=5 bare_lf=0 sha256=e53fd103e0bca7261458e3a46f95cd6b4726420350052a6076b876dae1243966
  - data/reports/objective_rounds/objective_041_clean_clone_verification/full_regression.log bytes=3013 crlf=37 bare_lf=0 sha256=7b664cb13a21b1d61d080b6a3059e7179c3355e699be2c5d4ef12521818c659c
  - scripts/capture_real_frame.py bytes=12800 crlf=0 bare_lf=346 sha256=9f2095c0a863218d8027830d570c7562723ad0e14f723d67c0f4fd142ad7e034（错误闭环修复，见步骤4 根因四）
  - tests/test_real_coverage_audit.py bytes=16771 crlf=0 bare_lf=427 sha256=d8ce47c7f52d5521447e42a86caed45ee1ff3f55cd6741ef721956237c6876be（新增 1 项回归测试）
  - 换行披露：上述两个被修复文件在工作中为纯 LF（crlf=0），因此在干净克隆上会成为 eol_drift，与第 40 轮登记的 411 个 eol_drift 文件同类。本轮未把它们转换为 CRLF，因为换行策略仍待用户裁决；本轮新增的两个文件（scripts/audit_clean_clone_verification.py 与 tests/test_audit_clean_clone_verification.py）为统一 CRLF，可在干净克隆上往返。

实测（耗时、资源与其他真实测量）：

- 端到端实测耗时 7.00s（含一次克隆与四次校验器调用）；新测试 40 passed in 9.52s；账本追加前全量回归 1877 passed、8 skipped、1 warning，耗时 277.62s。
- 克隆侧：clone_exit_code=0；必需角色缺失 4（historical_iteration_manifest、objective_round_audit、real_nn_pilot_log、real_nn_pilot_report）；源码树 files=303 sha256=ae26734ba282947be9b395ec2b4294b7f3f2380d88150ddd072b2608885ccd5e，克隆内已提交 handoff.json 登记 files=291 sha256=9f20f9d6d39e980fc32bb108ee976c6cc2f30a12b1b1a90978426cb74eab0dde，clone_source_tree_matches_recorded=False；handoff verify status=failed errors=164（evidence_hash_mismatch 85、evidence_missing 73、other 6）；轮次审计 status=failed errors=428、affected_rounds=38（artifact_missing 352、round_report_hash_mismatch 35、artifact_hash_mismatch 38、historical_manifest_missing 1、objective_hash_mismatch 1、other 1）。
- 工作区侧：必需角色缺失 0；源码树 files=305 sha256=2845bf287b197b89a579ee65235512a4d38c76e7ba50213335b5aaac8548184f，工作区 handoff.json 登记 files=303 sha256=a64b1d83a2ddd5974a35dfc5504424199fc2823ccc76ca74ab9066129f98e32f（差异来自本轮两个尚未提交的新文件）；handoff verify status=failed errors=5（evidence_hash_mismatch 1、other 4）；轮次审计 status=failed errors=2（已知的 objective_034 漂移）。
- 比较结论：new_blocker_kinds=required_role_missing；new_error_categories 的 handoff_verify 为 evidence_missing，round_audit 为 artifact_missing、historical_manifest_missing、objective_hash_mismatch、other；clean_clone_verified=False；clone_introduced_new_blockers=True；redacted_tokens=23。

本轮新增的直接证据（第 40 轮未覆盖）：

1. 交接校验入口不可移植（结构性，observed）：scripts/handoff.py 第 906-907 行逐字比较 handoff["root"] 与 --root；克隆内 handoff.json 的 root 为 D:\xiix，因此在任何不同路径的克隆上 handoff verify 必然报 handoff root mismatch，与文件内容无关。这独立于第 40 轮的换行与忽略规则结论。
2. 必需角色 objective_round_audit 的不可复现是构造性的（observed）：该文件被 .gitignore 排除（第 40 轮已登记），且其内容包含 generated_at 与 wall_ms。本轮对同一未变更账本运行同一审计器两次，输出仅这两个字段不同（generated_at 2026-12-05T01:17:10.441692+00:00 对 2026-12-05T01:30:41.719401+00:00；wall_ms 314.038 对 293.782），sha256 分别为 7ee960ebd9617c1da088e3af518fc582a0a1b5c47646912584490be6262195bc 与 16f56497260efb92b82ecdb62e66c171589b8372a68cfc22c4bcae3adf3ccd50。因此该必需角色的哈希在任何重新生成之后都不可能保持不变。
3. 克隆侧 178 个交接证据的差异分类（derived，由 observed 字节按明确方法计算）：identical 20、仅换行差异 83、内容差异 2（HANDOFF.md 与 github_sync.json，克隆拿到的是未提交的旧版本）、克隆中缺失 73、工作区中缺失 0。83 加 2 等于 85，与克隆侧 evidence_hash_mismatch 计数一致；73 与 evidence_missing 计数一致。
4. 克隆内已提交的 handoff.json 落后（observed）：generated_at=2026-12-03T17:21:34.200672+00:00，登记源码树 291 文件，克隆实际 303 文件。这是链状态文件刻意不提交的直接后果，不是文件损坏。

对第 40 轮与更早口头结论的只追加更正：

- 更正一：第 40 轮报告称"14 个必需证据角色 0 个可复现"，本轮以真实克隆直接确认其中 4 个角色在克隆中缺失，但同时发现另外两个此前未登记的失败来源——交接校验入口的 root 路径绑定，以及 objective_round_audit 的时间可变性。第 40 轮的结论方向不变，失败原因清单需要扩充。
- 更正二：第 40 轮把"clone_source_tree 与登记值不一致"归因于链状态文件未提交；本轮确认该差异为 12 个文件（291 对 303），并给出已提交 handoff.json 的生成时间作为独立佐证。
- 更正三：本轮未对任何已被账本绑定的文件做修改；第 36、37、38、39、40 轮的脚本、测试、报告与证据文件均未改动。

独立验证方式、验证者和结果：

- 机制一（外部 oracle）：git 自己 materialize 克隆文件；克隆内运行的是已提交的 scripts/handoff.py 与 scripts/audit_objective_rounds.py，不是工作区当前代码。
- 机制二（独立复刻）：测试内独立复刻源码树摘要算法，不调用被测实现；脱敏白名单取自 git ls-files 与 REQUIRED_EVIDENCE_ROLES。
- 机制三（负对照）：测试断言 verify 前后 git status --porcelain 完全一致（脚本对被审计仓库只读）；断言 --redact 后报告不含未跟踪路径 token，未加 --redact 时保留。
- 验证者：本轮全部由同一 Agent 执行，无第三方或独立 Agent 复核。因此本轮实测结论标记为 unverified（observed 与 derived 成立，但未独立验证）。
- 未验证项：@computer-use 要求的主机能力 computer.use 在本会话未挂载；本轮再次以 tool_search 正则 computer_ 查询，命中 0。按既定决策不用脚本或其他通道替代，仅登记缺口。

## 【步骤3：结果自评】

评分：8/10

- 功能跑通：克隆、两侧校验、比较、脱敏、退出码与输出落盘全部按预期执行；40 项新测试全绿；账本追加前全量回归 1877 passed、8 skipped。扣分点：退出码 1 表示克隆引入新阻塞项，属于真实结论而非工具故障，但需要在账本中登记 expected_failure。
- 稳定性：单次实测 7.00s。测试中的集成用例使用临时 git 仓库与桩校验器，属控制材料（fixture），只用于验证比较与脱敏逻辑，不计入真实能力证据。重复运行同一审计器会改变 generated_at 与 wall_ms，这是被测对象的性质，已作为发现登记。
- 可复用性：脚本只读、只写临时目录，参数化完整（--root、--handoff、--scratch、--out、--redact、--json），可直接用于后续任何轮次的交接前自检。
- 错误闭环：本轮实际出现并修复的三处缺陷见步骤4，均已重跑验证。
- 本次运行实际出现的问题：v1 产物必须移出仓库；工作区基线的 5 个交接错误中，3 个由本轮尚未提交的新文件引起（源码树哈希、process Git state、github sync 脏文件），1 个来自被忽略且时间可变的审计输出，1 个是已知的 objective_034 漂移；本轮 8 个绑定产物中有 2 个为纯 LF，在干净克隆上会失配（见步骤2 换行披露）；账本追加后的首次全量回归出现 1 项失败（tests/test_real_coverage_audit.py::test_cli_forwards_independent_group_gate），根因与修复见步骤4 根因四。
- 本轮证据支持：干净克隆上交接校验与轮次审计必然失败；克隆引入了工作区没有的阻塞类别 required_role_missing；交接校验入口存在路径绑定的结构性缺陷；必需角色 objective_round_audit 构造性不可复现；克隆侧 178 个交接证据中 83 个仅因换行失配。
- 本轮证据不支持：任何"总目标已推进"的结论；不证明真实任务闭环、真实语料覆盖或模型评测；不证明第 34 轮漂移可恢复；不构成对总目标的完成判定。

## 【步骤4：修正迭代（未跑通则必填）】

本轮功能已跑通，但开发过程中出现三处实际缺陷，均已定位根因、修复并重跑：

- 根因一：v1 版本逐条打印全部阻塞项，标准输出达 189 KB，并把 73 条被忽略路径写入待提交产物；复核发现该产物含 418 个既未跟踪也不属于必需角色的路径 token，违反第 39、40 轮确立的脱敏原则。
  - 修复：重写为只输出分类计数与有界样例（SAMPLE_LIMIT=10），新增 --redact，以 git ls-files 与 REQUIRED_EVIDENCE_ROLES 为白名单替换未跟踪路径 token，只保留替换计数；完整原始报告留在临时目录并写入 raw_report_path。v1 产物未删除，已移出仓库至 C:\Users\ADMINI~1\AppData\Local\Temp\astralpilot_clean_clone_oqy7fono\v1_superseded_clean_clone_verification.json（sha256 a6ee9bed4e33b095579307d03d89f5db2c72e1a4c9e74dc97c74be8cd16f1634，262337 字节），未提交入库。
  - 二次运行：v3 实测 redacted_tokens=23，产物由 262337 字节降到 21239 字节。
- 根因二：退出码实现与文档不一致。文档声明 1 表示克隆引入了新的阻塞项，实现却只要存在任何阻塞项就返回 1；由于 4 个必需角色必然缺失，退出码恒为 1，掩盖了"克隆是否引入新问题"这一真正问题。
  - 修复：新增工作区基线侧（同一组检查、同一批命令、同一套分类），new_blocker_kinds 只保留克隆侧新出现的类别，退出码改为 0、1、2 三态并与文档一致。
  - 二次运行：new_blocker_kinds=required_role_missing，退出码 1 获得确定含义。
- 根因三：v1 与 v2 通过 sys.path.insert 加 from scripts import audit_objective_rounds 取工作区基线，会在测试中污染 sys.modules，并可能遮蔽真实 scripts 包。
  - 修复：工作区基线改为子进程调用仓库自带 CLI，--out 指向临时目录，与克隆侧完全对称；新增测试断言源码中不存在该 import。
- 根因四：账本追加后的首次全量回归出现 1 项失败。tests/test_real_coverage_audit.py::test_cli_forwards_independent_group_gate 在该文件第 389 行抛出 FileExistsError: [Errno 17] File exists: ...\corpus\login_20261205_014515_997225.png，抛出点为 scripts/capture_real_frame.py 的 target.open("xb")。
  - 根因：save_capture 的目标文件名只由 datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f") 决定，并使用排他创建 open("xb")。本机时钟粒度下连续调用会得到相同时间戳：实测连续 200000 次调用只产生 52 个不同时间戳，重复 199948 次。该测试在同一循环内连续保存 3 张同标签图片，落在同一时钟滴答时即同名冲突。失败发生在文件创建阶段，早于任何账本逻辑，因此与本轮账本追加无关；同一测试文件在修复前单独重跑为 18 项全绿，说明触发依赖时序，属既有偶发缺陷。
  - 修复：scripts/capture_real_frame.py 在选定目标路径时，若同名已存在则依次尝试 {label}_{stamp}_{collision_index}.png，超过 1000 次后抛 FileExistsError；manifest 记录最终路径；其余行为与返回结构不变。该文件未被任何账本轮次或交接证据绑定（已核对账本 artifacts 与 handoff evidence_files），因此原地修复，无需新建文件。
  - 新增测试：tests/test_real_coverage_audit.py 增加 test_save_capture_disambiguates_identical_timestamps，用冻结时钟在同一时间戳下连续保存两张不同图片，断言两次路径不同、第二张已落盘且文件名以 _1.png 结尾。
  - 二次运行：tests/test_real_coverage_audit.py 由 18 项增至 19 项，全部通过；定稿后的全量回归结果写入 post_append_full_regression_final.log。
- 未淘汰任何方案；无需回退。

## 【本轮最终结果】

- 本轮功能是否通过：通过。最小功能（只读干净克隆直接验证器、40 项测试、脱敏证据）已落盘并实测。
- 证据是否足以进入下一模块：足以支持"交接与审计链在干净克隆上不可复现"这一结论的下一轮处置，但不足以支持任何总目标推进。
- 保留、回退或淘汰方案：保留本轮脚本与测试；不回退；不淘汰。
- 下一轮最小验证目标：处置本轮新发现的两项结构性缺陷之一——交接校验入口的 root 路径绑定，或必需角色 objective_round_audit 被忽略且时间可变。二者都需要先取得用户裁决，因为修复会触及已被哈希绑定的文件，或需要放宽角色要求。
- 距离总目标仍缺少的材料、能力或权限：真实独立语料 daily_training 与 sign_in（20 独立组、38 唯一帧）；四类真实任务闭环的真实输入授权；三个标签政策确认；目标文本裁决；换行策略裁决；4 个被忽略必需角色的处置；4 个未提交链状态文件的处置；主机能力 computer.use 未挂载。
- 本轮 GitHub 同步状态：本轮按第十二节执行一次同步；实际结果以 github_sync.json 为准（提交前本文件无法预知 commit SHA）。
- 总目标状态：not_complete。
