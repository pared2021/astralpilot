# 第 37 轮：干净克隆可复现性预检与证据哈希绑定体检

## 【本轮任务】

- 本轮假设：账本按"工作区字节"登记的证据哈希，在 HEAD 的干净检出上仍然成立。
- 最小功能：只读预检 `scripts/audit_clean_clone_reproducibility.py`，用 `git cat-file --filters` 实测 HEAD 在"当前 git 配置"与"强制 core.autocrlf=false"两种情况下的检出字节，并与登记哈希比对，按根因分成四类。
- 使用的原始材料：真实账本 `data/reports/objective_rounds.jsonl`（meta + 36 轮）、真实 git 对象库、真实工作区文件。控制材料仅用于测试：在临时目录构造并显式设置 `--local core.autocrlf` 的真实 git 仓库。
- 成功判据：每个绑定得到可复核的根因分类，且与手工 `git cat-file --filters` 探针逐项一致；四类结果在构造仓库中被预先写好的期望覆盖。
- 失败判据：把 content_drift 判成 eol_drift（或反之）；把不在 HEAD 的路径判成可复现；或脚本修改任何被登记的文件。
- 独立验证机制：预先写好期望结果的确定性测试与负对照（第九节第 1、5 项）。真实工作区结论没有第三方复核，按第九节只能标记为"实现已运行，真实工作区结论未独立验证"。
- 要消除的不确定性：登记哈希失配到底来自换行转换、内容变更，还是文件根本不在仓库里——这三者的修复方式完全不同。

环境事实（observed）：`computer-use` 插件 v1.1.6 仍为启用状态，但本会话未挂载任何 `computer_*` 主机工具；本轮未使用桌面控制，未发送任何键鼠输入。标签政策仍为 `pending_user_confirmation`，本轮未训练、未部署、未改写冻结报告。

## 【步骤1：编码实现】

- 技术选型：纯标准库 + `git` 子进程，只读；因为要判断的事实完全由 git 的检出规则与对象库决定，任何自造换行逻辑都会失真。
- 最小基线方案：手工 `git cat-file --filters` / `git cat-file blob` 逐个比对（本轮已实际执行，作为对照），再把同一判定固化为可复跑脚本。
- 依赖：不新增依赖。仅使用 Python 3.12 标准库与已安装的 git。
- 命令：

```powershell
python scripts/audit_clean_clone_reproducibility.py --root D:/xiix --out data/reports/objective_rounds/objective_037_clean_clone_reproducibility/clean_clone_reproducibility.json
python -m pytest tests/test_audit_clean_clone_reproducibility.py --basetemp=C:/Users/Administrator/AppData/Local/Temp/astralpilot_pytest_basetemp -q
```

- 预期结果：退出码 0 表示全部绑定可复现；1 表示存在 eol_drift / content_drift / not_in_head；每个非 reproducible 绑定打印根因分类、角色与所属轮次。
- 外部成功判据：分类可由 `git cat-file --filters HEAD:<path>` 与 `git -c core.autocrlf=false cat-file --filters HEAD:<path>` 的原始输出逐条复核。
- 外部失败判据：分类与上述两条命令的原始输出矛盾；或脚本在 `--out` 之外产生副作用。

## 【步骤2：运行验证】

- 实测：扫描 438 个绑定，按 (路径, 登记哈希) 去重后 422 个唯一绑定，耗时 23.81 秒。分类结果：
  - reproducible 13
  - eol_drift 52
  - content_drift 6
  - not_in_head 351
- 也就是说：422 个证据哈希绑定中，只有 13 个能在 HEAD 的干净检出上复现。
- eol_drift（52）：HEAD 的 blob 等于登记哈希，但系统级 `core.autocrlf=true`（来源 `C:/Program Files/Git/etc/gitconfig`，非仓库级也非用户级）会把检出写成 CRLF，因此检出形式不等于登记的 LF 哈希。这类可以被仓库级 `.gitattributes` 修复。
- content_drift（6）：
  - `github_sync.json`、`.gitignore`（第 32 轮）：生命周期状态文件，登记后按契约被改写，轮次审计已对它们豁免哈希相等。
  - `data/reports/handoff/round_summary_independent_reverify.md`（第 34 轮）：已知漂移；登记哈希既不等于 blob（`812cc462…`）也不等于检出形式（`ffc587be…`）。
  - 第 36 轮的 `recoverability_run.log`、`new_tests.log`、`full_regression.log`：**本项目自身引入的缺陷**。这三个日志的工作区字节是混合换行（`full_regression.log` 为 32 个 CRLF + 1 个裸 LF，裸 LF 来自我写入的 `exit_code=%d\n` 表头）。git 归一化后 blob 为全 LF、检出为全 CRLF，两者都不等于登记的混合字节，因此**在任何换行策略下都不可复现**。
- not_in_head（351）：绝大多数是 `data/reports/objective_rounds/objective_0xx_*/` 下被 `.gitignore` 忽略的证据目录（本地保存、不入库，属既有决定），干净克隆根本不会产生这些文件，因此这些哈希绑定无法从仓库验证。
- 手工复核（`manual_spot_check.log`）：三个样本的 worktree / checkout / forced-LF / blob 四个哈希与换行计数逐项一致，包括对第 36 轮混合换行日志的根因确认。
- 新增测试：14 项全绿（`new_tests.log`，退出码 0）。
- 全量回归：1773 passed / 8 skipped / 1 warning / 219.41s（`full_regression.log`，退出码 0）；第 36 轮基线为 1759 passed，多出的 14 项即本轮新增。
- 输入、输出文件及 SHA-256：
  - `scripts/audit_clean_clone_reproducibility.py` `feb9d8889e3690f0915d6e23163203247c7fd35708521108d07ca9b77548c4b2`
  - `tests/test_audit_clean_clone_reproducibility.py` `9e1ede8587f0479bfe1f2c4746b6dd2cfc0df32633dbbc956928183f820fbbbc`
  - `clean_clone_reproducibility.json` `7f01d2169d64367a321062aab8dbfef82aa7dab53000eee5f53eca4c44a80bd0`
  - `run.log` `b0e5ac9c85e933ba8863c71a902cf15b26ef066d620815f75350767af12fdb9e`（含 `exit_code=1`，登记为 expected_failure）
  - `manual_spot_check.log` `5d33c3ef2a0370d0165a4f393c291dcdd48d158499d8745264f65ace47345568`
  - `new_tests.log` `dd36b2a9df614e579bffbcc806cbe7fc08b47874241211ffd3f4604ee9689d32`
  - `full_regression.log` `9c185580221915d4108543c5d7b6c1520475b4a8193e3f4b7d6324d980871fea`
- 独立验证：判定器结论与手工探针逐项一致，但该探针由同一实现者编写与执行，按第九节不构成独立验证；真实工作区结论标记为 unverified（第三方）。构造仓库上的四类判定由预先写好期望的测试独立固定。
- 本轮证据自身的可复现性：`clean_clone_reproducibility.json`、`run.log`、`manual_spot_check.log`、`new_tests.log`、`full_regression.log` 均为统一 CRLF（裸 LF 计数为 0），本报告同样以统一 CRLF 写入，因此本轮绑定在当前系统配置下可往返。这是针对第 36 轮缺陷的直接修正。

## 【步骤3：结果自评】

- 功能跑通：四类根因分类在真实工作区与构造仓库上都给出确定性结果，退出码语义符合设计。
- 稳定性：422 个唯一绑定、每个两次 git 调用，23.81 秒完成；结果可重复。
- 可复用性：脚本只读、参数化（`--root` / `--ledger` / `--round-id` / `--out`），可用于任意后续轮次的绑定体检。
- 错误闭环：本轮定位并修正了第 36 轮遗留的混合换行缺陷（见步骤4）；同时发现该缺陷无法通过事后修改挽回，因为登记哈希已被账本钉死。
- 本次运行实际出现的问题：第 36 轮三个日志的混合换行导致永久不可复现；`core.autocrlf` 为系统级配置，换机器结果可能不同；`scripts/audit_evidence_recoverability.py` 的两处已知缺陷（删除文件误判为 missing_file、不扫描账本 meta 目标哈希）因哈希绑定冻结而无法在本轮修改。
- 本轮证据支持什么：证据哈希绑定的可复现性远低于预期（13/422）；失配可按根因分成换行转换、内容变更、不在仓库三类；第 36 轮三个日志的失配是本项目自身引入的混合换行缺陷。
- 本轮证据不支持什么：不支持"加 `.gitattributes` 就能让全部绑定可复现"——它只能修复 52 个 eol_drift，对 6 个 content_drift 与 351 个 not_in_head 无效；不支持在当前工作区直接启用 `eol=lf`，因为那会改变 52 个已通过绑定的本地字节，把它们从 passed 变成 failed。
- 评分：8.5/10

## 【步骤4：修正迭代（未跑通则必填）】

- 本轮最小功能一次跑通，未发生方案淘汰；未淘汰任何既有路径。
- 实际修正一处（第 36 轮遗留缺陷）：
  - 根因：第 36 轮写日志时用 `write_bytes(text.encode('utf-8'))`，其中表头 `'exit_code=%d\n'` 是裸 LF，而捕获的子进程 stdout 是 CRLF，混合换行无法通过 git 归一化往返。
  - 修复：本轮所有日志改为先把 `\r\n` 归一化为 `\n`，再用 `Path.write_text(..., encoding='utf-8')` 写出，在 Windows 上统一成为 CRLF；并新增换行一致性检查，确认本轮五个证据文件裸 LF 计数均为 0。
  - 二次运行结果：本轮五个证据文件的 blob 为全 LF、检出为全 CRLF、工作区为全 CRLF，三者一致；第 36 轮三个日志的不可复现性则已无法挽回，因为其登记哈希已被账本绑定，改写登记哈希或改写历史都被契约禁止。
- 未修正且不打算在本轮修正：`scripts/audit_evidence_recoverability.py` 的两处缺陷。该文件的哈希已被第 36 轮账本条目绑定，修改它会使第 36 轮变为 failed 并破坏 `tests/test_audit_objective_rounds.py::test_project_objective_round_ledger_is_valid` 的硬断言，因此修复只能以新文件形式在后续轮次落地。

## 【本轮最终结果】

- 本轮功能是否通过：通过。最小功能（干净克隆可复现性预检）已实现、已测试、已在真实工作区实测。
- 证据是否足以进入下一模块：足以支撑"证据哈希绑定在干净克隆上基本不可复现"这一结论，并给出按根因分类的修复边界；但真实工作区结论未获第三方独立复核。
- 保留、回退或淘汰方案：保留预检脚本；不淘汰任何路径；不回退第 35、36 轮产物。
- 下一轮最小验证目标（均需用户裁决，本轮不擅自执行）：
  - 是否新增 `.gitattributes` 固定 `eol=lf`。收益是修复 52 个 eol_drift；风险是它会改变这些文件在本地的工作区字节，可能把当前通过的绑定变成失配，因此必须先决定是否同时接受一次性重新登记。
  - 351 个 not_in_head 绑定（多为被忽略的证据目录）是否需要改变入库策略，或改为在账本中显式标注"本地证据、不入库"。
  - 第 36 轮三个日志与第 34 轮报告的永久不可复现绑定如何处置（只追加处置结论，或扩展审计接受已登记漂移）。
- 距离总目标仍缺少的材料、能力或权限：`daily_training`、`sign_in` 真实独立语料（当前 6/8），真实模型评测无法进行；三个缺口标签的用户确认；四类真实任务闭环所需的真实输入授权（`real_input_authorized=False`）；电脑操控主机能力 `computer.use` 未在本会话挂载。
- 本轮 GitHub 同步状态：本轮按第十二节执行一次同步；实际结果以 `github_sync.json` 为准（提交前本文件无法预知 commit SHA）。`handoff.json` 与 `HANDOFF.md` 仍为第 35 轮重建版本且未提交，本轮未重建。
- 总目标状态：not_complete。
