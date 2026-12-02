# objective_025_map_blind_baseline — map 盲帧基线与候选模型信任链

【本轮任务】
假设：历史真实 map 帧未进入生产模型训练，可作为独立盲测；候选模型探针与完成审计器必须拒绝伪来源、自算 SHA、CLI 同步伪造、重复加权、输出覆盖、模型/OOD 替换、TEMP 模型竞态、Windows junction 竞态和过期生产锚点。最小功能是冻结预声明划分，并将信任锚改为“轮次账本→trust artifact→原始来源链→精确字节加载”；材料为历史 map 原图、四张 live map 帧、生产模型/OOD、现有测试。成功判据是聚焦测试、改动文件 Ruff、账本绑定基线及已测负对照通过；失败判据是任一坏输入被接受、输出越界/覆盖、校验后加载替换、生产工件无法加载或审计器接受未绑定工件；独立验证由未参与实现的 Agent 复核。

【步骤1：编码实现】
- 技术选型：复用 `UiNetPredictor`、轮次 JSONL 账本与不可变 trust artifact，不新增依赖；Torch/ONNX/OOD 均从已校验字节加载。
- 最小基线：真实帧来源白名单、严格 16:9、逐帧 SHA-256、模型/OOD/checkpoint/embedding 内部绑定；外部信任链增加账本 artifact 哈希、split manifest 哈希、source_manifest 路径/哈希和输入 manifest 集合一致性。
- 探针修改：`scripts/evaluate_new_model_probe.py` 一次读取账本/trust/split/source/input manifest 并解析同一 bytes；拒绝重复 manifest、重复帧、同 SHA 别名和错轮 split；推理使用固定图像字节；model/OOD 通过 `InferConfig.model_bytes/ood_bytes` 加载；输出仅允许 trust 目录直属 JSON，拒绝一切既有输出，并在 Windows 目录链锁内用 `CREATE_NEW` 独占创建、同句柄回读校验，移除 `os.replace` 覆盖路径。
- 审计器修改：`scripts/audit_objective_completion.py` 不再创建可替换的 TEMP 模型目录，改为将 checkpoint、ONNX、OOD 的精确 bytes 传入 `InferConfig`；加载后复核原工件哈希。`astralpilot/perception/uinet/infer.py` 新增 `onnx_bytes` 与纯逻辑 `artifact_name`，ONNX session、labels checkpoint 和对齐验证均不再按路径重读；Torch/OOD 保留精确 bytes 加载。
- 生产锚点修复：`TRUSTED_PRODUCTION_SHA256` 同步到 objective_025 冻结 split `production_baseline` 已绑定的 checkpoint/OOD，并纳入当前批准 ONNX；新增 `production_approval_manifest.json` 将冻结 split 哈希与 checkpoint/ONNX/OOD 三件工件路径、哈希一起绑定。审计器在规范项目根要求该清单存在且逐项一致，缺失或错配均 fail-closed；新增生产根目录双后端 smoke、批准链缺失/错配负对照与真实 checkpoint/ONNX/OOD 加载中磁盘替换回归，避免只凭当前文件现状硬编码。
- 交接修复：`scripts/handoff.py` 对自定义 `--audit` 报告改为选择对应的 `run.<报告名>.json`，不再固定误读正式 `run.json`；新增回归测试证明自定义审计报告可构建并通过哈希校验。
- 完整代码：最终脚本/测试冻结到 `data/reports/objective_rounds/objective_025_map_blind_baseline/snapshot_final11/`；final10 保留真实生产加载回归，final9 保留自定义审计交接修复，final8 保留为独立终审的核心快照，第一轮失败实现保留在 `failed_external_anchor/`，中间版本保留在 `snapshot_before_trust_hardening/`、`snapshot_ledger_bound_before_review2/`、`snapshot_review2_before_final_fix/`、`snapshot_review3_before_model_snapshot/`、`snapshot_review4_before_byte_binding/` 与 `snapshot_final/`。
- 依赖及安装命令：不新增依赖；`pip install -e .`。
- 复现命令：
```
pip install -e .
python -m pytest tests/test_evaluate_new_model_probe.py tests/test_objective_completion_audit.py tests/test_cli_knn.py -q -o addopts=''
python -m ruff check astralpilot/perception/uinet/infer.py scripts/audit_objective_completion.py scripts/evaluate_new_model_probe.py tests/test_cli_knn.py tests/test_objective_completion_audit.py tests/test_evaluate_new_model_probe.py
python scripts/evaluate_new_model_probe.py --root "D:/xiix" --ledger "data/reports/objective_rounds.jsonl" --round-id "objective_025_map_blind_baseline" --trust-artifact "data/reports/objective_rounds/objective_025_map_blind_baseline/split_manifest.json" --manifest "data/reports/iteration140_real_map_sample/corpus_final/manifest.json" --out "data/reports/objective_rounds/objective_025_map_blind_baseline/production_baseline_reproduce.json"
```
- 预期：基线 exit 0 但 known-match 允许为 0；伪造 trust、伪来源、fixture、帧哈希篡改、CLI OOD 替换、重复 manifest、trust/snapshot 覆盖、同 SHA 别名、帧替换、父目录替换和 junction 替换均被拒绝。
- 外部成功判据：聚焦测试、Ruff、基线、负对照及独立竞态复审符合；外部失败判据：坏输入被接受、来源链可替换、输出越界/覆盖或模型/OOD/ONNX 校验后替换仍通过。

【步骤2：运行验证】
- 实测：final8 首次聚焦回归 **143 passed / 3 skipped / 1 failed**，唯一失败是账本证据分类与历史 live 引用；修正后复跑 **144 passed / 3 skipped / 0 failed**，原始日志 `focused_tests_final8_fixed.log`。
- final8 Ruff：**All checks passed!**，原始日志 `ruff_final8.log`。
- 预声明：历史 holdout SHA-256 `2f8dfec4…`，与四张 live map 的 pHash 距离 **24/24/30/24**；live 两两距离 24–36，阈值 5。
- final8 基线：1 帧，top1=`main_menu`，confidence=0.8762，known=false，OOD=0.7685，top1/known-match **0/1**，mean_wall_ms=301.26，gate=`null`；这是失败基线，不作为能力通过。报告 SHA-256 `953f13f5…`，日志 `4c41f62b…`。
- 前轮全量回归：**1594 passed / 7 skipped / 0 failed**（1601 collected，exit 0，`full_regression_final5.log`）；final8 全量回归 exit 0；final9 全量回归 **1601 passed / 7 skipped / 0 failed**（1608 collected，236.15 s，exit 0，`full_regression_final9.log`）；final10 全量回归 **1604 passed / 7 skipped / 1 warning / 0 failed**（247.26 s，exit 0，`full_regression_final10.log`，SHA-256 `f187a824…`）；final11 全量回归 **1603 passed / 7 skipped / 2 failed**（280.67 s，exit 1，`full_regression_final11.log`，SHA-256 `87016a85…`），两项失败均为 objective_025 报告/账本尚未绑定导致的 `failed != partial`。
- final9 交接回归：**24 passed**，Ruff **All checks passed!**；新增自定义 `--audit` 的 `run.<报告名>.json` 选择与构建/校验测试，原始日志 `handoff_tests_final9.log`、`ruff_handoff_final9.log`。
- final10 真实生产工件回归：**3 passed**，覆盖生产根目录 Torch/ONNX 加载、split 锚点一致、加载期间替换 checkpoint/ONNX/OOD 磁盘路径后仍使用原 bytes；Torch 精确比对分类头，ONNX 精确比对 logits/embedding。日志 `production_anchor_tests_final10_retry.log`，SHA-256 `0e0712c1…`。
- final11 批准链与 OOD 回归：**4 passed**，新增三工件批准清单、缺失/错配 fail-closed 负对照，并直比 OOD bank/labels/features/class mean/shared precision、温度、分位数和 calibration。日志 `production_anchor_tests_final11_retry.log`，SHA-256 `4bfbc90e…`；改动文件 Ruff **All checks passed!**。
- final10 Ruff：仓库级 `ruff check .` 暴露 **815 个既有问题**，exit 1，完整失败证据保留在 `ruff_final10.log`，未冒充全仓通过。
- 第五轮独立终审：23+4 测试、Ruff、probe exit 0；确认两项 High——输出 junction 竞态、审计器 TEMP 模型竞态——及一项 Medium 账本漂移。报告 `independent_review_final5.md`，SHA-256 `7576bde2…`；JSON `fe5c158c…`。
- 第六轮独立终审确认竞态修复有效，但发现生产审计锚点仍绑定旧模型哈希；final10 已同步到 objective_025 冻结 split 的 `production_baseline`，并补真实生产根目录与 bytes 替换回归。
- 第七轮独立终审：High 0、Medium 2、Low 1；确认 final6 的锚点过期与 mock/临时根问题已关闭，但 ONNX 批准链未进入 split/ledger、报告/账本漂移且 final10 未入账，另指出 OOD 测试缺数组直比。final11 已增加独立批准清单、fail-closed 校验与 OOD 直比；final8 独立复审进行中。
- final8 新增负对照：`test_write_json_rejects_junction_replacement_race` 使用真实 Windows junction 替换输出父目录，受保护文件 SHA 不变；`test_production_snapshot_loader_uses_bytes_without_temp_models` 证明审计器直接传 bytes 且不创建 TEMP 模型；`test_onnx_model_identity_uses_exact_bytes` 证明 ONNX session 接收 bytes。
- SHA-256：模型 `66ad47ee…`，ONNX `bfe44378…`，OOD `3003bf73…`，split `1149d380…`，批准清单 `cd5b1f86…`；final11 snapshot manifest `d75bdfd6…`；探针 `9ea18b0b…`，审计器 `df00ba25…`，infer `2efa7bfa…`，handoff `7085a5db…`。
- 独立验证状态：第五轮、第六轮发现已修复；第七轮两项 Medium 已由 final11 实现修复。final8 独立复审因剩余预算不足被停止，未形成报告，标记 unverified；不得据 final11 本地测试宣称独立通过。本地账本对恶意同用户篡改的抗性仍为 unverified，需外部签名或干净 Runner。

【步骤3：结果自评】
- 功能跑通：冻结盲帧、账本绑定 trust、来源链、失败基线、输出保护、Torch/ONNX/OOD 字节加载、审计器无 TEMP 模型和生产根目录双后端锚点加载已运行。
- 稳定性：CLI 不接受模型/OOD 路径或哈希；输入不得重复；split 必须匹配轮次；输出仅限 trust 目录直属新文件；Windows 目录链在写入期间锁定并拒绝 reparse point；审计器不创建可替换模型快照，生产工件锚点与冻结 split 一致。
- 可复用性：split/candidate trust artifact 与精确字节加载可用于后续 map/daily_reward/mail 候选模型。
- 错误闭环：Ruff F401、OOD 末尾篡改、伪来源、CLI 哈希伪造、输出越界、重复加权、trust/split/snapshot 覆盖、帧/model/OOD 替换、TEMP 模型竞态、junction 竞态、Torch 后端 ONNX 路径 KeyError、过期生产锚点、ONNX 测试内部对象错误假设、批准链缺失和 OOD 参数覆盖不足均定位并修复/补测。
- 评分：8.0/10。功能与错误闭环较强，但 final11 全量回归尚未在账本绑定后复跑，final8 独立复审未完成，且真实模型能力基线仍失败。
- 证据支持：生产模型在历史 map 盲帧上失败；探针和审计器能拒绝已测坏输入与竞态；当前批准 Torch/ONNX/OOD 可从精确 bytes 加载。证据不支持：微调有效、候选模型改善、加密签名信任根、真实任务闭环或总目标完成。

【步骤4：修正迭代】
- 首次失败：Ruff F401 `numpy` 未使用；删除后通过。
- 第二次失败：第一轮 OOD 末尾字节篡改仍生成报告；根因是只比较当前文件与推理器自报哈希，缺少外部锚。
- 第三次失败：独立 Agent 指出伪来源+自算 SHA、CLI 哈希同步伪造、`--out` 越界；根因是信任输入全来自 CLI/manifest 自身。
- 第四次失败：独立 Agent 指出重复 `--manifest` 可加权、`--out` 可覆盖 trust、candidate split 未校验身份；根因是集合比较丢重数、输出仅限制 root、split 字段未校验。
- 第五次失败：全量回归发现 snapshot `manifest.json` 被真实语料发现器收录；根因是发现器只排除 `artifacts` 清单。修正为同时排除无 `frames` 的 `files` snapshot 清单。
- 第六次失败：独立终审发现 snapshot 工件可覆盖、校验后帧可替换、同 SHA 别名可加权；修正为账本全工件保护、固定图像字节、全局 SHA 去重。
- 第七次失败：独立终审发现 model/OOD 校验后替换、私有快照可替换、trust 先哈希后解析；修正为 model/OOD/JSON 全部一次读取 bytes 并直接加载/解析同一 bytes。
- 第八次失败：第五轮独立终审发现输出父目录 junction 可在校验后替换并覆盖受保护 snapshot；根因是输出仍允许嵌套目录且使用 `os.replace`。修正为仅允许 trust 目录直属新 JSON，Windows 目录链锁内 `CREATE_NEW` 独占创建并回读校验；新增真实 junction 负对照。
- 第九次失败：第五轮独立终审发现审计器 TEMP 模型可被同用户替换，仍可加载恶意分类头并报告原 SHA；修正为删除 TEMP 模型目录，checkpoint/ONNX/OOD 全部从精确 bytes 加载，新增 ONNX bytes 与无 TEMP 回归测试。
- 第十次失败：字节加载后真实评测夹具出现 `torch:unbound` 身份不一致；根因是逻辑工件名丢失。新增 `artifact_name`，仅用于版本标识，不重新读取路径。
- 第十一次失败：Torch 后端构造 `InferConfig` 时误访问不存在的 `uinet.onnx` KeyError；改为仅在 ONNX 后端读取该路径，Torch 使用默认占位路径。
- 第十二次失败：临时交接构建对自定义 `--audit` 报告固定读取正式 `run.json`，导致哈希不匹配；改为按报告名选择 `run.<报告名>.json`，新增构建与校验回归测试。
- 第十三次失败：第六轮独立终审发现生产审计锚点仍指向旧 checkpoint/ONNX/OOD，导致当前批准工件加载返回 `None`；根因是模型发布后锚点未随冻结 split 更新。已按 objective_025 `production_baseline` 与批准 ONNX 更新三个哈希，并新增生产根目录双后端加载测试。
- 第十四次失败：新增 ONNX 替换测试错误访问正常 ONNX 路径不保留的 `_torch_model`，触发 `AttributeError`；根因是测试把 Torch 内部对象假设套到 ONNX。改为 Torch 精确比对分类头、ONNX 用确定性输入精确比对 logits/embedding，失败日志保留，复跑 **3 passed**。
- 第十五次失败：第七轮独立终审确认 ONNX 批准哈希只存在于代码常量与当前工件，未进入 split/ledger；根因是冻结 split 只记录 checkpoint/OOD，且没有独立三工件批准清单。final11 保留冻结 split 不变，新增 `production_approval_manifest.json` 绑定 split 哈希与三工件路径/哈希，审计器对规范根实施缺失/错配 fail-closed。
- 第十六次失败：final11 首跑出现 `NameError: _resolve`，根因是误用了探针模块的路径辅助函数；改用本项目根内的受限固定路径解析后，四项测试与 Ruff 复跑通过。第七轮 Low1 同时通过直比 OOD 数组、标定参数和 calibration 关闭。
- 第十七次失败：final11 全量回归在账本绑定前运行，`test_project_objective_round_ledger_is_valid` 与 `test_process_requirements_use_objective_round_ledger` 因轮次状态从 `partial` 变为 `failed` 失败；根因是报告已定稿但账本仍指向 final9/旧报告。按受控交接协议停止 final8 复审，保留失败日志，串行绑定 final11 后重跑这两项与正式完成审计。
- 二次验证：final8 聚焦修正后 **144 passed / 3 skipped**，Ruff 通过，真实基线仍 0/1；轮次审计 `errors=[]`、21 passed / 4 partial；final9 全量回归 **1601 passed / 7 skipped**；final10 全量回归 **1604 passed / 7 skipped / 1 warning**；final11 四项生产/批准链测试 **4 passed**；final11 全量回归绑定前 **1603 passed / 7 skipped / 2 failed**，失败原因仅为账本漂移。
- 残余：账本不是加密签名；外部签名/干净 Runner 未执行，保持 unverified。仓库级 Ruff 的 815 个既有问题未在本轮扩修。

【本轮最终结果】
- 本轮功能：final11 实现、四项真实生产/批准链测试与 Ruff 已通过；final11 全量回归绑定前仅两项账本漂移失败。受控交接轮将串行绑定 final11、重跑失败项与正式完成审计；final8 独立复审未完成，标记 unverified。
- 总目标：not_complete；真实语料 5/8、NN 真实评测和真实任务闭环仍未完成。
- 保留/回退：保留预声明 split、信任链探针、失败实现、无效负对照与全部旧快照；final11 作为当前工程快照保留，但独立验收未完成，不得据此训练或部署候选。
- 下一轮最小目标：恢复后先读取 handoff 与最终审计，完成 final11 独立复审/正式审计闭包，再实现 split-bound map 微调驱动的 dry-run 与泄漏拒绝。
- 恢复：/goal resume 后先读取本报告与最终审计，再按 handoff 的 `implement_map_holdout_finetune_driver` 动作执行。
