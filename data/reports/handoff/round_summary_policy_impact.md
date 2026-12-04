# 第 38 轮：换行与入库策略影响评估（两项待裁决策略的量化）

## 【本轮任务】

- 本轮假设：第 37 轮测出的失配可以通过"固定 eol=lf"与"把被忽略的证据入库"两项策略修复，且修复不会破坏现有可复现绑定。
- 最小功能：只读评估器 `scripts/audit_evidence_policy_impact.py`，对每个绑定同时测量"当前 git 配置检出"与"强制 LF 检出"，给出 eol=lf 的反事实影响；并对不在 HEAD 的绑定做 .gitignore 规则归属与字节统计。
- 使用的原始材料：真实账本 `data/reports/objective_rounds.jsonl`（meta + 37 轮）、真实 git 对象库、真实 .gitignore、真实工作区文件。控制材料仅用于测试：在临时目录构造并显式设置 `--local core.autocrlf` 的真实 git 仓库。
- 成功判据：每个绑定得到可复核的反事实分类；不在 HEAD 的绑定全部归因到具体规则；分类可由 git 原始输出复核；五类 eol 影响与三类不入库原因在构造仓库中被预先写好的期望覆盖。
- 失败判据：把"会破坏"判成"会修复"（或反之）；归因到错误规则；或脚本修改任何文件。
- 独立验证机制：预先写好期望结果的确定性测试与负对照（第九节第 1、5 项）。真实工作区结论没有第三方复核，按第九节只能标记为"实现已运行，真实工作区结论未独立验证"。
- 要消除的不确定性：两项待裁决策略各自的收益与代价。此前只有"当前状态"测量，没有"改变策略后会怎样"的测量。

对第 37 轮报告的只追加更正（observed）：第 37 轮报告写"本轮未重建交接快照"，但实际在推送后执行了 `handoff.py build`（源码树 `21eeda87…`、178 个证据文件）。该报告哈希已被账本绑定，不得改写，故在此登记更正。该报告还写"本轮绑定在当前系统配置下可往返"，实测其两个新源文件与账本 meta 目标文件为 eol_drift，措辞过宽，一并更正。

## 【步骤1：编码实现】

- 技术选型：纯标准库 + `git` 子进程，只读；反事实必须由 git 自己按不同配置检出，不能用自造换行逻辑近似。
- 最小基线方案：手工 `git cat-file --filters` 与 `git check-ignore -v` 逐项比对（本轮已实际执行，作为对照），再把同一判定固化为可复跑脚本。
- 依赖：不新增依赖。仅使用 Python 3.12 标准库与已安装的 git。
- 命令：

```powershell
python scripts/audit_evidence_policy_impact.py --root D:/xiix --out data/reports/objective_rounds/objective_038_policy_impact/policy_impact.json
python -m pytest tests/test_audit_evidence_policy_impact.py --basetemp=C:/Users/Administrator/AppData/Local/Temp/astralpilot_pytest_basetemp -q
```

- 预期结果：退出码 0 表示模拟不会破坏任何当前可复现绑定；1 表示会破坏至少一个（回归风险）；每个绑定给出 eol_lf_impact；不在 HEAD 的绑定按规则分组并给出字节数。
- 外部成功判据：分类可由 `git cat-file --filters HEAD:<path>`、`git -c core.autocrlf=false cat-file --filters HEAD:<path>` 与 `git check-ignore -v -- <path>` 的原始输出逐条复核。
- 外部失败判据：分类与上述命令的原始输出矛盾；或脚本在 `--out` 之外产生副作用；或新增了 .gitattributes、修改了 .gitignore。

## 【步骤2：运行验证】

- 实测：扫描 446 个绑定，按 (路径, 登记哈希) 去重后 430 个唯一绑定，耗时 33.94 秒。
- eol=lf 反事实影响：
  - stays_reproducible 0
  - would_become_reproducible 54
  - would_become_broken 19
  - stays_broken 6
  - not_in_head 351
- 由此得到两条结论：
  - 当前可复现绑定共 19 个，**全部**会在 eol=lf 下失配（它们按 CRLF 登记）；固定 eol=lf 会让可复现绑定从 19 个变成 54 个（净 +35），但同时打破全部 19 个，并改变这 19 个文件在本地的字节，可能使相关轮次在本地重算时变为 failed。
  - 6 个 stays_broken 是任何换行策略都修不好的：`github_sync.json`、`.gitignore`（第 32 轮生命周期文件）、第 34 轮报告、以及第 36 轮三个混合换行日志。
- not_in_head 351 个：全部为 ignored_by_rule（untracked_not_ignored 0、missing_file 0），分布在 43 条 .gitignore 规则，合计 9,743,742 字节（9.29 MB）。单条规则影响最大的是 `.gitignore:220`（objective_028，42 个绑定 / 544,238 字节）。也就是说这 351 个绑定不是意外遗漏，而是每一条都被显式忽略规则挡住。
- 新增测试：14 项全绿。
- 全量回归：1787 passed / 8 skipped / 1 warning / 224.90s（`full_regression.log`，退出码 0）；第 37 轮基线为 1773 passed，多出的 14 项即本轮新增。
- 输入、输出文件及 SHA-256：
  - `scripts/audit_evidence_policy_impact.py` `d477272fd97c24681a477e2997f2a6bfa7e718d521f8678130e273814282cf19`
  - `tests/test_audit_evidence_policy_impact.py` `18fca0c67883638751c7a332e7c5ace0f47d035148cfc9046d168a9b7f347d8d`
  - `policy_impact.json` `15c5fb295c12c8ad8d42ac66202351f9ade02948a78c06ce555e3bc08868215f`
  - `run.log` `83519d3ca30877355729bf337161ae72a73f2581f063d78dcacac866fe39f5c1`（含 `exit_code=1`，登记为 expected_failure）
- 独立验证：判定结论与手工 git 命令一致，但由同一实现者编写执行，不构成独立验证；真实工作区结论标记为 unverified（第三方）。构造仓库上的五类 eol 影响与三类不入库原因由预先写好期望的测试独立固定。
- 本轮证据自身的换行一致性：`policy_impact.json` 与 `run.log` 裸 LF 计数为 0。

## 【步骤3：结果自评】

- 功能跑通：五类 eol 影响与三类不入库原因在真实工作区与构造仓库上都给出确定性结果；退出码语义符合设计。
- 稳定性：430 个唯一绑定、每个两次 git 调用加一次 check-ignore，33.94 秒完成。
- 可复用性：脚本只读、参数化，可在任何策略变更前后复跑以对比影响。
- 错误闭环：本轮登记并更正了第 37 轮报告中的两处与实际不符的表述（交接快照重建、可复现性措辞过宽）；更正以只追加方式记录在第 38 轮报告，未改写第 37 轮任何已绑定文件。
- 本次运行实际出现的问题：一次工具调用因模板中未转义反引号而解析失败，改为逐行拼接后重写成功；`scripts/audit_evidence_recoverability.py` 的两处已知缺陷仍因哈希绑定冻结而未修。
- 本轮证据支持什么：eol=lf 的净收益为 +35 个可复现绑定，代价是打破全部 19 个现有可复现绑定；351 个不入库绑定全部由显式忽略规则造成，合计 9.29 MB。
- 本轮证据不支持什么：不支持"直接加 .gitattributes 即可"——它会让当前通过的 19 个绑定失配；不支持"把 351 个绑定全部入库"是安全的——9.29 MB 中可能含截图与数据集，是否允许上传属用户裁决范围，契约禁止未经授权上传含账号信息的截图与未授权数据集。
- 评分：8.5/10

## 【步骤4：修正迭代（未跑通则必填）】

- 本轮最小功能一次跑通，未发生方案淘汰；未淘汰任何既有路径。
- 实际修正一处（本轮自身）：
  - 根因：写入脚本时在 JavaScript 模板字符串中使用了未转义的反引号，导致 `run_code` 解析失败（expecting ';'）。
  - 修复：改为逐行字符串数组拼接，完全不使用反引号，重写后一次写入成功并通过 14 项测试。
- 未修正且不打算在本轮修正：`scripts/audit_evidence_recoverability.py` 的两处缺陷（删除文件误判为 missing_file、不扫描账本 meta 目标哈希）。该文件哈希已被第 36 轮账本条目绑定，修改它会使第 36 轮变为 failed 并破坏 `tests/test_audit_objective_rounds.py::test_project_objective_round_ledger_is_valid` 的硬断言；本轮的 `audit_evidence_policy_impact.py` 以独立实现覆盖了"文件已从工作区删除仍按 HEAD 评估"这一情形。

## 【本轮最终结果】

- 本轮功能是否通过：通过。最小功能（策略影响评估器）已实现、已测试、已在真实工作区实测。
- 证据是否足以进入下一模块：足以把两项待裁决策略的收益与代价量化到具体绑定与字节；但真实工作区结论未获第三方独立复核，且两项策略本身仍需用户裁决。
- 保留、回退或淘汰方案：保留评估器；不淘汰任何路径；不回退第 35、36、37 轮产物。
- 下一轮最小验证目标（均需用户裁决，本轮不擅自执行）：
  - 换行策略：是否接受"固定 eol=lf 换取 54 个绑定可复现、同时打破 19 个现有绑定"这一取舍；若接受，是否同时授权对这 19 个绑定重新登记哈希（重新登记属于改写已登记哈希，必须显式授权）。
  - 入库策略：43 条忽略规则、351 个绑定、9.29 MB 是否全部、部分或维持不入库；若部分入库，需先做隐私与授权审查（是否含账号信息截图、是否属未授权数据集）。
  - 6 个任何策略都修不好的绑定如何处置（只追加处置结论，或扩展审计接受已登记漂移）。
- 距离总目标仍缺少的材料、能力或权限：`daily_training`、`sign_in` 真实独立语料（当前 6/8），真实模型评测无法进行；三个缺口标签的用户确认；四类真实任务闭环所需的真实输入授权（`real_input_authorized=False`）；电脑操控主机能力 `computer.use` 仍未在本会话挂载。
- 本轮 GitHub 同步状态：本轮按第十二节执行一次同步；实际结果以 `github_sync.json` 为准（提交前本文件无法预知 commit SHA）。
- 总目标状态：not_complete。
