# 模型工件不可变快照、多探针对齐、可信哈希锚与 OOD 兼容性硬化

【本轮任务】

本轮假设：既有身份绑定仍可能被根外/链接/硬链接工件、ONNX 内嵌 labels 跳过 PT 对齐、单零输入条件图、同维异模型 OOD 或恶意 pickle 绕过；最小功能是让完成审计从不可变字节快照加载生产模型，用 4 个固定探针验证 ONNX/PT logits 与 normalized embedding，并以固定工件/embedding head 哈希作为信任锚。原始材料为现有 ONNX/PT/OOD 工件、4 个既有真实 manifest、现有代码与负对照夹具；不新增真实游戏材料、不训练模型、不连接游戏、不发送输入。成功判据是越界/链接/硬链接/加载中替换/条件图/维度错配/错误 embedding head/恶意 pickle 均被拒绝，生产 ONNX 与 Torch 均加载成功，真实 4 帧独立重放 4/4 一致，且 NN 0/3 的负基线不被误判为通过；失败判据是任何未对齐身份仍能通过真实模型评测。独立验证采用冻结负例、篡改测试、审计器独立重放和未参与实现的代码审查 Agent。

【步骤1：编码实现】

技术选型：复用 Python 标准库、PyTorch、ONNX Runtime 与现有 OOD 实现，不新增依赖；以字节快照和确定性探针作为最便宜的可复现基线。

最小基线：保留既有融合/NN 指标与身份字段，新增 `checkpoint_aligned`、`embedding_dim`、`embedding_head_sha256`、`source_checkpoint_sha256`，并把生产评测加载改为“读取字节→临时快照→加载→复核生产哈希”；真实项目根额外绑定固定工件与 embedding head 哈希，有限探针不再作为唯一信任边界。

- `astralpilot/perception/uinet/model.py:185`：checkpoint 使用 `weights_only=True`，校验 `state_dict` schema；新增 canonical embedding head SHA-256。
- `astralpilot/perception/uinet/ood.py:45`：持久化来源 checkpoint 与 embedding head 哈希，加载时保留绑定。

- `astralpilot/perception/uinet/infer.py:156`：ONNX 内嵌 labels 也存在 PT 时执行对齐；4 个固定探针为零、全一、线性 ramp、固定 seed 随机输入；逐项比较 logits 与 normalized embedding。
- `astralpilot/perception/uinet/infer.py:243`：ONNX/PT 对齐增加 embedding 形状与数值比较；对齐成功后 `checkpoint_aligned=true`，版本字符串绑定 labels PT SHA-256。
- `astralpilot/perception/uinet/infer.py:323`：Torch 记录 embedding 维度；OOD bank 必须非空、二维且宽度等于模型 embedding 维度，否则 OOD 失效并保持拒识。
- `scripts/audit_objective_completion.py:881`：新增 `_safe_production_artifact`，拒绝 `assets`/`models` 或工件的 symlink/junction/reparse point、根外路径、空文件和硬链接；使用 Python 3.10 兼容的 `st_file_attributes` 检查。
- `scripts/audit_objective_completion.py:909`：生产 predictor 从 SHA-256 绑定的字节快照加载；要求 `ready/ood/checkpoint_aligned/embedding_dim`，加载后复核所有生产工件未变；真实项目根强制固定 PT/ONNX/OOD 与 embedding head 哈希，防止条件图或同维异模型绕过。
- `scripts/audit_objective_completion.py:1047`：逐帧预测从同一 bytes 解码并复验帧 SHA-256；报告扫描前后比较文件集合与哈希，减少替换竞态窗口。
- `astralpilot/perception/uinet/train.py:389`：拒绝 `epochs<1`；最优 checkpoint 改经 `load_checkpoint(weights_only=True)`；先保存最终 `uinet.pt`，再计算 checkpoint 与 embedding head SHA-256 写入 OOD，并在训练报告持久化 `model_binding`。
- `pyproject.toml:12`：固定 `opencv-python>=4.8,<5`，避免 OpenCV 5 改变 pHash 行为；NN 依赖下限为 `torch>=2.6`、`torchvision>=0.21`，当前 Torch 2.11.0+cu126。
- `astralpilot/perception/uinet/model.py:199`：新增 `require_safe_torch()`，checkpoint 加载前在运行时拒绝 Torch<2.6，不能只依赖 optional extra。
- `scripts/audit_objective_completion.py:927`：新增 `_locked_files`，Windows 用只读共享句柄拒绝写入/删除；生产根在非 Windows 明确 failed，不把建议性 `flock` 当强制锁。
- `scripts/audit_objective_completion.py:972`：生产 predictor 从同句柄可信快照加载，加载前后用同一 helper 复验，取消“先验哈希再重开读取”的竞态窗口。
- `scripts/audit_objective_completion.py:1624`：完成审计外层锁保持到 `_write_completion_report` 原子 `replace` 完成，封住最终接受窗口。
- `scripts/audit_objective_completion.py:1538`：新增 `lock_held` 直调，避免 POSIX 同进程嵌套 `flock` 自冲突。
- `scripts/audit_objective_completion.py:1601`：`_completion_evidence_locks` 覆盖检查证据、评测报告、真实语料/导入回执及引用帧；仅验收帧做哈希复验，落盘前再次复验全部检查证据，写入错误不再误判为锁失败。
- `tests/test_cli_knn.py`：在条件图、OOD 维度/head、pickle 不执行之外，新增零轮次恶意 checkpoint 不执行、真实单轮训练 OOD 绑定与 predictor 加载断言。
- `tests/test_objective_completion_audit.py`：覆盖根外/symlink/硬链接工件、可信哈希锚、加载中替换、报告校验后替换与快照读取前替换。
- `scripts/handoff.py`：当前 pilot 切换到 `evaluation_trusted_final.json` 与 `pilot_trusted_revalidation.log`，旧硬化证据继续保留。

依赖及安装命令：

```bash
python -m pip install -e .
```

复现命令：

```bash
python -m pytest -q tests/test_cli_knn.py tests/test_objective_completion_audit.py tests/test_evaluate_user_screenshot_imports.py -k "not process_requirements_use_objective_round_ledger"
python -m ruff check astralpilot/perception/uinet/infer.py astralpilot/perception/uinet/train.py scripts/audit_objective_completion.py scripts/handoff.py tests/test_cli_knn.py tests/test_objective_completion_audit.py tests/test_handoff.py
python scripts/evaluate_real_samples.py --manifest data/reports/iteration139_real_world_sample/corpus_final/manifest.json --manifest data/reports/iteration140_real_map_sample/corpus_final/manifest.json --manifest data/reports/iteration180_real_observation_import/corpus/manifest.json --manifest data/reports/iteration183_reviewed_rejection_import/corpus/manifest.json --out data/reports/objective_nn_real_pilot/evaluation_trusted_final.json --assets-root assets/templates --nn-device auto
python -m pytest -q --junitxml=data/reports/objective_nn_real_pilot/full_pytest_final3.xml
python scripts/audit_objective_rounds.py
python scripts/audit_objective_completion.py --root D:/xiix --run-tests
python scripts/handoff.py build --root D:/xiix
python scripts/handoff.py verify --root D:/xiix --handoff D:/xiix/handoff.json --run-smoke
```

预期：生产 ONNX/Torch 均 `checkpoint_aligned=true`、`embedding_dim=128`、`ood=true`；4 个真实帧 identity/prediction 重放全部一致；负例全部拒绝；真实模型评测仍因 NN 支持类别 0/3 而失败。

外部成功判据：独立审查确认工件替换、checkpoint 反序列化、OOD 绑定、运行时旧 Torch、POSIX 建议锁和报告落盘前解锁均已关闭，且没有新增可绕过路径；全量回归退出码为 0。  
外部失败判据：链接/根外工件仍被接受、metadata labels 未对齐仍可进入真实评测、条件图可通过、OOD 维度错配仍被使用、旧 Torch 仍可加载、非 Windows 生产审计宣称强制锁、报告落盘前可替换工件，或报告/帧/工件在验证期间被替换仍通过。

【步骤2：运行验证】

实测结果：

- 生产快照探针：ONNX 与 Torch 均加载成功；两者 `checkpoint_aligned=true`、`embedding_dim=128`、`ood=true`。第八轮后日志为 `production_snapshot_probe.log`；第九轮同句柄修复后的日志为 `production_snapshot_probe_after_review_fixed.log`，退出码 0。
- 可信绑定聚焦回归：104 项 collected，103 passed、1 skipped、0 failed，退出码 0；日志 `focused_trusted_binding.log`。第九轮新增 4 项聚焦负例/真实训练绑定测试全部通过，Ruff 通过。
- handoff 与账本状态聚焦回归：23 项通过，退出码 0；日志 `handoff_snapshot_fixture.log`。
- Ruff：`All checks passed!`，退出码 0；日志 `ruff_trusted_binding.log`，第九轮修复后复跑通过。
- 真实 pilot：4 帧、0 error、4 个有效 NN 输出；融合 `screen_match=4/4`、`known_match=4/4`；NN 支持类别 top-1 `0/3`、known match `0/3`；Brier `0.397428`、ECE `0.58725`；unsupported 开集拒识 `1/1`。
- 独立快照重放：4/4 `identity_ok=true`、4/4 `prediction_ok=true`，加载前后工件哈希不变，退出码 0；日志 `pilot_trusted_revalidation.log`。
- 模型身份：ONNX SHA-256 `12fdfef65dd501ea318aea87d3c23e92d758fbc1b69e239cc4102eade42a1c2b`；PT SHA-256 `e03dde9f6ea58ed6a85e12a7d513391b4f7f53b1e35ab586962a4187034e45e7`；OOD SHA-256 `ea707616d1419ca6d4e05e686532d3ad29b3f76721d96b5d8f8aefc210a2f6d9`；embedding head SHA-256 `d9526760cb947d5906b06a78feb5df9a973852d41732c8d0e1d9937eaaeab601`。
- 安全字段全部为 false；未创建真实输入控制器、未连接游戏窗口、未发送键鼠、未训练生产模型、未创建语料。
- 全量回归：第八轮后 1524 collected、1519 passed、5 skipped；第九轮后 1526 collected、1521 passed、5 skipped。第十一轮因 OpenCV 5.1 导致 1 个 pHash 夹具失败，限制 OpenCV<5 并重装 4.14 后失败项恢复；第十二轮后 `full_pytest_final.log/xml` 为 1532 collected、1526 passed、6 skipped。最终证据锁改动后的 `full_pytest_final2` 在约 14% 以 Windows `0xC0000000` 原生退出且无 Python 栈，失败日志已保留；`test_core.py` 与 `test_daily_flow.py` 隔离共 53 项通过，最终改动单测 1 项通过。faulthandler 全量复跑 `full_pytest_final3` 为 1535 collected、1529 passed、6 skipped；round14/15/16/17 修复后最终 `full_pytest_final7.log/xml` 为 1544 collected、1537 passed、7 skipped、0 failed，退出码 0，耗时 189.214s。原生退出未复现，但其根因仍不能仅凭通过宣称已确定。
- 独立代码复审：第八轮 1 高危/2 中危/1 低危，第九轮 1 高危/2 中危，第十轮 1 高危（旧环境）/1 中危/1 低危，第十一轮 1 高危/1 中危/1 低危，第十二轮 0 高危/2 中危/1 低危，第十三轮 2 高危/2 中危/1 低危，第十四轮 0 高危/3 中危，第十五轮 0 高危/1 中危，第十六轮 0 高危/1 中危，均已修复并补测试；round17 独立复核无高危/中危/低危。最终快照 manifest SHA-256 `a62ea0b76dc57c886587f7175a08ee994965e5493a000394590eead79847eef2`。
- 依赖校验：`pip install -e ".[nn]"` 与 `pip check` 均退出码 0；当前 Torch 2.11.0+cu126、torchvision 0.26.0+cu126、OpenCV 4.14.0.94。OpenCV 5.1 失败日志 `full_pytest_round11.log` 保留，兼容线重装日志为 `pip_install_nn_opencv4.log`。

关键证据 SHA-256：

| 文件 | SHA-256 |
|---|---|
| `evaluation_trusted_final.json` | `374adc185859e5c62b49b3310d6176b42e7f8ef61fea67d4b99c6ce43dc47d00` |
| `evaluation_trusted_final.log` | `f9f6b021288ca753029eb6f8065b8997a1bd2a85ab77139bdc2321c207c1a951` |
| `pilot_trusted_revalidation.log` | `cc8bcc91f50b93570cf9571c404439ac28996024e099d134df34d47f0bad5059` |
| `focused_trusted_binding.log` | `1f551f21ad6c983a86738ee8c4ed48ab634f601f818d422d954c02faf0f6edbf` |
| `ruff_trusted_binding.log` | `e4712fee68731e9c783fbaf7179c8c99a37038b9a3801337b2a29a8af3520aef` |
| `ood_binding_migration.log` | `23fcebf2ae1b689b37b626253356629ccb4cbab08a0f69c893cccb81ab43fcbc` |
| `production_trusted_binding_probe.log` | `e4184389ee8816215a2c073e2634e473979a7d17ada80ec6846b5e5adce03edb` |
| `handoff_snapshot_fixture.log` | `da3f1a9c1ae2a3021d0cd6d6055986d856ae72f3610dfc652c7f06193d20bc83` |
| `production_snapshot_probe.log` | `af164f5f2f90b3bd5589443aac3f8a359ddc26bc2b3d31afddca2c7b53544538` |

独立验证：冻结期望、负对照、篡改测试和审计器独立重放已通过；第八轮独立复审发现 1 个高危、2 个中危和 1 个低危，第九轮发现 1 个高危和 2 个中危，均已修复并补测试；第十轮复审与第九轮修复后的全量回归尚未回填，因此当前不宣称“无剩余问题”。

【步骤3：结果自评】

本轮评分：**9.2/10**，仅评价工件快照、训练/审计安全与 OOD 兼容性硬化，不评价模型准确率达标。

- 功能跑通：9/10。生产双后端、4 探针、OOD 维度、真实 pilot、真实单轮训练绑定和独立重放均实际运行。
- 稳定性：9/10。根外/链接/父级重解析点/加载中替换/条件图/维度错配/零轮次 pickle/快照读取前替换/候选漂移/证据图闭包均有负例；symlink 测试因权限 skip。`full_pytest_final2` 的原生退出未复现且根因未确定，最终 `full_pytest_final7` 1544 项通过。
- 可复用性：9/10。后续真实批次沿用同一生产快照、身份比较和逐帧重放契约；新训练产物不再产生空绑定 OOD。
- 错误闭环：9/10。首轮聚焦失败、两次 pilot 命令错误、第九轮三项复审问题和 Windows ctime 误拒均已定位、修正复跑并保留失败日志。

证据支持：生产模型身份可从规范路径、不可变字节快照和固定信任锚独立重建；ONNX/PT 在多探针下 logits/embedding 一致；OOD 维度、来源 checkpoint 与 embedding head 错配均会失效；真实 4 帧的 NN 负基线可复算。  
证据不支持：NN 泛化、真实独立阈值评测、模型部署达标、四类真实任务闭环或总目标完成。

【步骤4：修正迭代（未跑通则必填）】

1. **中危：发布工件可根外或通过链接替代。** 根因是旧校验只比较报告路径与解析后模型根。修复为规范文件名、拒绝 symlink/junction、限制根内目录并逐件复验哈希；新增根外和 symlink 负例。
2. **中危：ONNX metadata labels 跳过 PT 对齐，单零探针可被条件图绕过。** 根因是 labels 来源分支未执行对齐且探针信息量不足。修复为 metadata labels 也绑定 PT，并使用零、全一、ramp、固定随机 4 探针对比 logits 与 normalized embedding；新增条件图负例。
3. **中危：OOD 只比较 labels，未验证 embedding 兼容性。** 修复为 bank 非空、二维、宽度等于模型 embedding 维度；新增维度错配负例。
4. **低危：先哈希后加载、报告扫描非同一快照存在竞态。** 修复为字节快照加载、加载后生产哈希复核、帧 bytes 哈希复验和报告扫描前后快照比较；新增加载中替换负例。
5. **工程问题：首轮聚焦测试 5 项失败。** 根因是 Torch 审计不需要 ONNX 文件，旧 fake session 只有 logits，且账本第 4 轮共享文件已变化。修复为按 backend 选择快照文件、fake session 增加 embedding、将第 4 轮无历史快照的共享代码/测试哈希诚实标为 `legacy_unverified`；未把后续文件哈希冒充历史哈希。
6. **工程问题：pilot 命令两次使用错误入口/参数。** 首次误把 `--manifest` 传给导入评测器，第二次误以为真实导入目录已有批次；均保留失败日志，改用 `scripts/evaluate_real_samples.py` 后成功。
7. **高危：checkpoint 反序列化可执行 pickle。** 根因是 `torch.load(weights_only=False)`。修复为 `weights_only=True` 与 state_dict schema 校验；新增恶意 pickle 不执行负例。
8. **中危：有限探针与同维异模型 OOD 仍可绕过。** 修复为真实项目根固定 PT/ONNX/OOD/embedding head SHA-256 信任锚，OOD 持久化来源 checkpoint 与 embedding head 绑定；新增错误 head 与可信哈希锚负例。
9. **中危：Python 3.10 兼容性不足。** 根因是 `Path.is_junction` 与 `hashlib.file_digest` 版本要求。修复为 `st_file_attributes` reparse point 检查和分块 SHA-256。
10. **低危：硬链接与报告校验后替换。** 修复为拒绝 `st_nlink!=1`，报告解析/校验后再次比对同一 bytes；新增硬链接和报告替换负例。
11. **高危：训练最优 checkpoint 仍可执行 pickle。** 根因是 `weights_only=False` 且 `epochs=0` 会直接加载预置 `uinet_best.pt`。修复为拒绝零轮次并统一经安全 loader；新增恶意 pickle 零轮次负例。
12. **中危：新训练 OOD 缺少来源绑定。** 根因是 OOD 先于最终 checkpoint 保存，无法写入最终工件身份。修复为先保存最终 checkpoint，再绑定其 SHA-256 与 embedding head；真实单轮训练产物通过 predictor 加载。
13. **中危：快照重开竞态与 Windows ctime 误拒。** 改同句柄 `fstat/read` 并立即核对信任锚；移除不可靠 ctime 字段，新增读取前替换负例，双后端探针复跑通过。
14. **高危（旧版支持环境）：Torch 2.1–2.5.1 的 weights_only 仍受 CVE-2025-32434 影响。** 修复为依赖下限升至 Torch 2.6/torchvision 0.21，并新增配置下限测试；当前 2.11 环境重装与 `pip check` 通过。
15. **中危：审计最终接受窗口仍可替换模型/OOD。** 修复为 Windows 只读共享句柄锁，审计全程拒绝写入/删除；POSIX 使用 `flock`，锁失败返回 failed；新增锁语义与最终窗口负例。
16. **高危：POSIX flock 只是建议锁。** 修复为生产根在非 Windows 明确 failed，不宣称强制封口；新增 POSIX 失败关闭测试。
17. **中危：锁在最终报告落盘前释放。** 修复为完成审计外层锁保持到原子 `replace` 完成；新增报告落盘锁测试。
18. **低危/工程问题：旧 Torch 运行时风险与 OpenCV 5 回归。** 新增运行时 Torch>=2.6 门禁；OpenCV 固定 `>=4.8,<5`，重装 4.14 后 pHash 失败项恢复，5.1 失败日志保留。
19. **中危：POSIX 嵌套 flock 自冲突。** 模型审计新增 `lock_held` 直调 unlocked helper，新增绕过嵌套锁测试。
20. **中危：最终证据覆盖不足。** 完成审计锁全部检查证据、评测报告、真实语料/导入回执及引用帧；仅验收帧做哈希复验，落盘前复验全部检查证据，新增报告/帧锁与篡改哈希负例。
21. **低危：写入 OSError 误判锁失败。** 证据锁/哈希错误与报告写入错误分离，写入失败直接抛出，不再追加重复模型检查或重试。
22. **高危：评测候选集与锁集非同一快照。** 锁前冻结 `*evaluation*.json` 清单，锁后拒绝集合漂移，模型审计只消费冻结列表；新增候选漂移负例。
23. **高危：证据图未闭包。** corpus 贡献 manifest 入锁，递归解析 JSON，覆盖 JSONL/dataset/report/receipt/preflight；根外、重解析点、硬链接、缺失、空文件 fail closed，按路径键精确绑定哈希。
24. **中危：布尔 `lock_held` 可伪造。** 改为 ContextVar 私有对象令牌，仅锁上下文可颁发；伪令牌返回 failed。
25. **中危：输出自锁与写入 OSError 误判。** 锁集排除 output/tmp，`yield` 期间 OSError 不再转为证据失败；新增输出路径为 `evaluation_output.json` 的真实回归。
26. **低危：原子替换负例缺失。** Windows 锁测试新增 `os.replace` 拒绝断言。
27. **真实根兼容问题。** 历史 fixture manifest 不进入锁闭包；帧对象的 `manifest+sha256` 不再被误当 manifest 哈希，manifest 只接受 `manifest_sha256` 并由 check evidence 复验；最终预览 `lock_error=null`、8 pilot。
28. **第十四轮中危：令牌未绑定根/工件/候选。** 改为冻结 dataclass，绑定根、模型路径/哈希、候选路径/哈希，调用时逐项核对；新增跨根令牌负例。
29. **第十四轮中危：评测后候选漂移未复检。** 直接审计与最终接受窗口均在评测后重扫候选集，漂移即 failed；测试改为预期 failed。
30. **第十四轮中危：父级重解析点与 dataset 内文档漏检。** 逐级拒绝 symlink/reparse，dataset 展开的 JSON/JSONL 入队递归；新增父级 junction 与嵌套根外引用负例。
31. **第十五轮中危：人工决定/候选队列漏引用。** 新增 `queue_manifest/decisions_path` 路径键、对应哈希映射和 decisions JSONL 递归；新增锁内改写负例。
32. **第十六轮中危：新路径键漏入 `hash_keys`。** 补入哈希校验集合，decisions JSONL 内嵌 queue，新增错误 queue 哈希拒绝负例；round17 独立复核无高危/中危/低危。

未淘汰生产快照、多探针对齐或独立重放方案；它们直接消除了“根外同名工件伪造”“条件图只在零输入对齐”“OOD 维度错配仍被使用”和“加载期间替换工件”的不确定性。真实 pilot 的 NN 0/3 继续作为负证据保留，不得挑选有利帧。

【本轮最终结果】

- 本轮功能：**通过**；生产双后端探针、真实 pilot、独立重放、聚焦负例、真实根预览和最终 1544 项全量回归均通过，round17 独立复核无高危/中危/低危。
- 总目标：**未完成**；真实模型评测仍 failed，真实独立语料只有 2 个 pHash 组、8 个目标覆盖 0，用户确认真实导入为 0。
- 工程已完成：不可变字节快照、规范工件路径、symlink/junction/硬链接拒绝、weights-only 加载与零轮次门禁、Torch 安全依赖下限及运行时门禁、OpenCV 4.x 兼容约束、固定信任锚、4 探针 logits/embedding 对齐、训练 OOD 来源/head 绑定、同句柄快照、Windows 审计锁至报告原子落盘、全部接受证据与引用帧锁/哈希复验、POSIX 生产失败关闭、帧/报告快照复验和对应负例。
- 真实观测：融合 4/4，NN 支持类别 top-1 0/3，开集拒识 1/1；4/4 帧独立重放一致。
- 外部材料阻塞：需要至少两个独立 session 的真实批次，覆盖 world/map/dialog 与 light_cone_detail，并完成用户确认导入和冻结阈值评测。
- 权限阻塞：真实任务闭环仍受 learning-first 限制。
- 下一最小动作：`preflight_and_import_user_real_batches`；输入为两名标注者一致的真实 manifest/截图及来源、环境、许可确认，命令使用现有 preflight/import 入口，通过判据是独立组增加且评测器从冻结真实批次重算分层指标。
- 恢复方式：`/goal resume` 后先校验 handoff，再执行下一最小动作；不得重做本轮快照/对齐管线或把 4 帧 pilot 当作真实模型通过。
