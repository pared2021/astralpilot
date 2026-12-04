# 第 39 轮：证据入库范围与隐私预检（被忽略目录的首次目录级实测）

## 【本轮任务】

- 本轮假设：第 38 轮给出的"351 个绑定合计 9.29 MB"足以支撑入库裁决。
- 最小功能：只读预检器 `scripts/audit_evidence_intake_readiness.py`，对"已跟踪文件"与"被忽略的 data/reports/ 目录"两个范围测量文件数、类型、字节、大文件与敏感模式命中；并提供 `--redact` 脱敏输出模式，使测量结果本身可以安全公开。
- 使用的原始材料：真实工作区、真实 git 索引、真实 .gitignore。控制材料仅用于测试：在临时目录构造并显式设置 `--local core.autocrlf=false` 的真实 git 仓库。
- 成功判据：两个范围的文件数、类型分布、字节、大文件与四类模式命中全部给出可复核计数；输出中不出现任何匹配到的值；脱敏输出的残留路径经模式扫描零命中。
- 失败判据：把"命中"写成"确认泄露"；把阈值造成的"0 个大文件"写成"没有大文件"；输出中出现任何匹配到的值；或脚本修改任何被统计文件。
- 独立验证机制：26 项确定性测试与负对照（含脱敏、排除、换行与不泄露值四组）。真实工作区结论没有第三方复核，按第九节只能标记为 unverified。
- 要消除的不确定性：入库决策的真实对象规模。此前只统计了"被账本绑定的那部分"，从未测量被忽略目录的实际内容。

## 【步骤1：编码实现】

- 技术选型：纯标准库加 `git` 子进程，只读。图片只读前 8 个字节识别格式，不解码、不上传；敏感内容只输出模式名称与命中次数，绝不输出匹配到的值。
- 最小基线方案：手工执行 `git ls-files`、`git ls-files --others --ignored --exclude-standard` 与逐目录字节统计（本轮已实际执行，作为对照），再把同一判定固化为可复跑脚本。
- 依赖：不新增依赖。仅使用 Python 3.12 标准库与已安装的 git。
- 命令：

```powershell
python scripts/audit_evidence_intake_readiness.py --root D:/xiix --scope data/reports --large-file-bytes 10485760 --exclude data/reports/objective_round_audit_intake_readiness_full.json --redact --out data/reports/objective_rounds/objective_039_intake_readiness/intake_readiness.json
python -m pytest tests/test_audit_evidence_intake_readiness.py --basetemp=C:/Users/Administrator/AppData/Local/Temp/astralpilot_pytest_basetemp -q
```

- 预期结果：退出码 0 表示未发现需要人工复核的项；1 表示存在图片、大文件或敏感模式命中；2 表示材料不可读。
- 外部成功判据：文件数与字节可由 `git ls-files`、`git ls-files --others --ignored --exclude-standard` 与 `Get-ChildItem -Recurse` 的原始输出复核；类型可由文件头 8 字节复核；大文件可由 `--large-file-bytes` 阈值与 `stat` 复核。
- 外部失败判据：计数与上述命令的原始输出矛盾；输出中出现任何 email、长数字串或凭据值；或脚本在 `--out` 之外产生副作用。

## 【步骤2：运行验证】

- 实测（`--large-file-bytes 10485760`，两次运行一致，耗时 12.29 秒 + 12.29 秒）：
  - tracked：646 个文件 / 10,483,628 字节（image 0、text 645、binary 1）；模式命中文件 114；非保留域名 email 文件 4；大文件 0。
  - ignored_in_scope（data/reports/）：10,289 个文件 / 10,866,165,772 字节（10.87 GB），其中 image 6,414 个 / 10,368,644,556 字节、text 3,735 个 / 69,042,875 字节、binary 140 个 / 428,478,341 字节；模式命中文件 875；非保留域名 email 文件 13；大文件 13。
  - ignored_files_outside_scope：44,956（仅计数；`--scope data/reports` 不覆盖这批文件，本轮未测量其类型与内容）。
  - needs_review_total：7,416。
- 模式命中总计：tracked 为 credential_keyword 179 / identity_keyword 597 / email 10 / email_non_reserved 7 / long_digit_run 196；ignored_in_scope 为 credential_keyword 681 / identity_keyword 4347 / email 3818 / email_non_reserved 1216 / long_digit_run 27493。
- 目录级字节（ignored_in_scope 前五）：objective_rounds 6,122 个 / 8,791,425,806 字节；iteration138_jsonl_train 88 个 / 298,318,824 字节；real_mail_capture 144 个 / 211,326,794 字节；iteration127_project_autonomous_click 102 个 / 139,999,645 字节；regression_post_iteration22 354 个 / 109,263,695 字节。
- 13 个大文件全部是模型权重：`iteration138_jsonl_train` 的 models、models_final、models_fixed 三个目录下各一组 uinet.onnx（31,133,496 字节）、uinet.pt（31,211,307 字节）、uinet_best.pt（31,216,275 字节），外加 `objective_025_map_blind_baseline/independent_review_final8/pytest_temp` 下 4 个同类文件。
- 非保留域名 email 的两类来源：
  - tracked 4 个文件共 7 处：`scripts/audit_objective_completion.py`（4）、`tests/test_objective_completion_audit.py`（1）、以及 `objective_033_login_corpus_import` 两个快照中的同名测试（各 1）。这些文件已在公开仓库中。
  - ignored 13 个文件中，4 个是 `data/reports/iteration203_peer_evolution/raw/` 下的第三方仓库 API 抓取结果（lmeszinc/starrailcopilot、moesnow/march7thassistant、onedragon_anything/starrailonedragon、shasnow/starrailassistant），email 形状串分别为 257 / 2760 / 3 / 776，其中非保留域名 139 / 300 / 1 / 754，高度疑似第三方提交者邮箱。
- 覆盖下界：ignored_in_scope 有 1 个文本文件被 4 MB 上限截断、未扫描 0 个；scanned_text_bytes 65,960,569 小于 text kind_bytes 69,042,875，因此文本模式计数是下界而非上界。
- 输出自身的路径泄露扫描（对完整输出的 10,935 条路径）：email 0 / long_digit_run 298 / identity_keyword 151 / credential_keyword 1。掩码分诊结论：298 条长数字全部为 18 至 20 位（288 条 19 位、7 条 20 位、3 条 18 位），出现在 .ruff_cache 目录名与纳秒时间戳目录名中，不是账号标识；151 条 identity 命中在剔除 guide 后为 0，根因是 guide 含 uid 子串；1 条 credential 命中是 `data/reports/real_mail_capture/` 下一个文件名含凭据关键字的 JSON（具体文件名不写入本报告，路径见本地完整输出）。
- 脱敏输出：8,806 字节，完整输出 3,985,424 字节，体积缩小约 453 倍；output_path_count 33，四类模式对残留路径的命中全部为 0，identity_hits_excluding_guide 为 0。
- 新增测试：26 项全绿（`new_tests.log`，退出码 0）。
- 全量回归：1813 passed / 8 skipped / 1 warning / 233.08s（`full_regression.log`，退出码 0）；第 38 轮基线为 1787 passed，多出的 26 项即本轮新增。
- 输入、输出文件及 SHA-256：
  - `scripts/audit_evidence_intake_readiness.py` `adaa049f0aa275be4367033953790629aca0ed350f6b0ca081130bd6c154a72d`
  - `tests/test_audit_evidence_intake_readiness.py` `e32d952dfb72a3fbcc5953c0bc471f05749c2c7cc74313bb3d044ffa699ea00a`
  - `intake_readiness.json`（脱敏）`d99a94f63c7d0e771a42b339b0f9ff0d4c23342ca11900ab2943dac491d55220`
  - `run.log` `e7e96212257adb759c42cb86bdeb86c7391973d9a0a6a4abb5b57212d9b35591`（含 `exit_code=1`，登记为 expected_failure）
  - `new_tests.log` `081ef3273ce089c57f3a4d23786b8f085d0fa13fc425a01542f248e3063eadb8`
  - `full_regression.log` `9e4a96848114b2e2ab1274eacca64e9a0db2423504328939f23bb4bf4efecad8`
  - 本地完整输出 `data/reports/objective_round_audit_intake_readiness_full.json` `e4a384397f122dffb1b9f4700e36053efc08116c8d28b3eef09c49c718ec3838`，3,985,424 字节，位于已忽略路径，不入库。
- 独立验证：判定结论与手工 git 命令一致，但由同一实现者编写执行，不构成独立验证；真实工作区结论标记为 unverified（第三方）。构造仓库上的类型判定、阈值、排除、脱敏与不泄露值由预先写好期望的 26 项测试独立固定。
- 本轮证据自身的换行一致性：脚本、测试、两个 JSON 与三个日志的裸 LF 计数均为 0。
- 账本自身的换行：`data/reports/objective_rounds.jsonl` 为纯 LF（追加后 40 行、裸 LF 40、CRLF 0），暂存时 Git 提示 LF will be replaced by CRLF。该文件不是任何轮次的绑定对象，因此第 37 轮的干净克隆可复现性预检没有覆盖它；它是 eol_drift 候选，处置并入第 38 轮登记的换行策略待裁决项，本轮不擅自改写。

## 【步骤3：结果自评】

- 功能跑通：两个范围的文件数、类型、字节、大文件与模式命中在真实工作区与构造仓库上都给出确定性结果；退出码语义符合设计。
- 稳定性：10,935 个文件、每个一次 stat 加最多一次 4 MB 读取，单次 12.29 秒完成；读预算未耗尽。
- 可复用性：脚本只读、参数化（scope、阈值、排除、脱敏），可在任何入库决策前后复跑以对比规模。
- 错误闭环：本轮内部登记并更正一处早期推断——此前把 tracked 的 10 处 email 命中推断为 .invalid 或 example 测试夹具，按域名白名单实测后不成立，其中 7 处域名不在保留白名单内。另对第 38 轮的统计口径作只追加说明：第 38 轮的 9.29 MB 统计对象是"被账本绑定的 351 个文件"，不是被忽略目录的实际内容，本轮首次给出目录级数字 10.87 GB；这是口径差异而非第 38 轮的计算错误，但此前以 9.29 MB 讨论入库裁决，尺度偏小约三个数量级。
- 本次运行实际出现的问题：脱敏模式的第一版被测试抓出两处缺陷，均已在本轮内修复（见步骤4）。
- 本轮证据支持什么：被忽略的 data/reports/ 实际为 10.87 GB，含 6,414 张 PNG 与 13 个超过 10 MB 的模型权重；其中 4 个文件是第三方仓库 API 抓取结果，含大量疑似第三方提交者邮箱；`real_mail_capture` 目录下存在文件名含凭据关键字的 JSON。
- 本轮证据不支持什么：不支持"未发现泄露"——图片只读 8 字节、未解码，命中只是复核候选；不支持把文本模式计数当上界——有 1 个文件被截断；不支持对 scope 外 44,956 个被忽略文件下任何结论——本轮未测量它们。
- 评分：8.5/10

## 【步骤4：修正迭代（未跑通则必填）】

- 本轮最小功能最终跑通；未淘汰任何既有路径。两处缺陷由本轮新增测试抓出并修复：
  - 根因一：脱敏模式保留 `top_level_bytes` 的前三段前缀，但当文件位于仓库浅层时该前缀就是文件名本身，脱敏输出仍会泄露文件名（测试 `test_redact_removes_findings_and_sample_paths` 失败）。
  - 修复一：新增 `_is_directory_prefix`，只保留确实覆盖其下文件的目录前缀，其余丢弃并计入 `redaction.dropped_top_level_entries`；补充测试 `test_redact_drops_top_level_entries_that_are_file_names`。
  - 根因二：完整输出落在 data/reports/ 下的已忽略路径后，第二次运行会把这 10,935 条路径的完整输出本身计入 ignored_in_scope，使已提交证据在干净克隆上无法复现（两次实测出现 10,289 与 10,290 的差异）。
  - 修复二：新增 `--exclude` 可重复参数，并自动排除本次 `--out` 路径；两次实测恢复一致（tracked 646、ignored_in_scope 10,289、needs_review_total 7,416）；补充测试 `test_exclude_removes_paths_from_both_groups` 与 `test_main_auto_excludes_its_own_out_path`。
- 另一处非缺陷修正：脚本与测试文件最初为纯 LF，按第 37、38 轮实测会在干净克隆上变成 eol_drift；本轮在最终字节上统一为 CRLF 并复核内容逐字节保留（裸 LF 计数 0），随后重跑新增测试与全量回归。
- 未修正且不打算在本轮修正：`scripts/audit_evidence_recoverability.py` 的两处已知缺陷仍因哈希绑定冻结而未修；`scripts/audit_objective_completion.py` 中 4 处非保留域名 email 形状串属于已公开文件，修改它会破坏第 32 轮绑定，故本轮只登记不修改。

## 【本轮最终结果】

- 本轮功能是否通过：通过。最小功能（入库范围与隐私预检器，含脱敏输出模式）已实现、已测试、已在真实工作区实测。
- 证据是否足以进入下一模块：足以把入库裁决的对象规模从 9.29 MB 修正为 10.87 GB，并指出三类具体风险对象（6,414 张截图、13 个模型权重、第三方 API 抓取中的疑似邮箱）；但真实工作区结论未获第三方独立复核，且入库与否本身仍需用户裁决。
- 保留、回退或淘汰方案：保留预检器与其脱敏模式；不淘汰任何路径；不回退第 35 至 38 轮产物。
- 下一轮最小验证目标（均需用户裁决，本轮不擅自执行）：
  - 入库策略：10.87 GB / 6,414 张 PNG / 13 个超过 10 MB 的模型权重 / 4 个含疑似第三方邮箱的抓取文件，是全部入库、部分入库还是维持不入库；若部分入库，需先做隐私与授权审查。
  - 第三方抓取文件处置：`iteration203_peer_evolution/raw/` 下 4 个文件含大量非保留域名 email 形状串，是否保留、是否纳入公开范围。
  - tracked 4 个文件中的 7 处非保留域名 email 形状串是否需要处理；处理会修改已被第 32 轮绑定的脚本，需显式授权。
  - 换行策略与 6 个任何策略都修不好的绑定处置，仍沿用第 38 轮登记的待裁决项。
- 距离总目标仍缺少的材料、能力或权限：`daily_training`、`sign_in` 真实独立语料（当前 6/8），真实模型评测无法进行；三个缺口标签的用户确认；四类真实任务闭环所需的真实输入授权（`real_input_authorized=False`）；电脑操控主机能力 `computer.use` 仍未在本会话挂载，已连续五轮。
- 本轮 GitHub 同步状态：本轮按第十二节执行一次同步；实际结果以 `github_sync.json` 为准（提交前本文件无法预知 commit SHA）。
- 总目标状态：not_complete。
