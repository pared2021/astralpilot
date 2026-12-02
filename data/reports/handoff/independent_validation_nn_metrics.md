# NN 指标与真实评测契约独立验证记录

## 验证范围

- `scripts/evaluate_real_samples.py` 的 NN 分类、校准、OOD 与非法输出处理。
- `scripts/evaluate_user_screenshot_imports.py` 的真实导入评测门禁。
- `scripts/audit_objective_completion.py` 的真实模型评测与 pilot 证据审计。
- 对应 pytest 负对照、真实四帧 pilot 和 handoff 证据角色。

## 第一轮独立复审

发现 1 个高危和 3 个中危问题：

1. 完成审计可接受错误模式、缺安全字段或不安全报告。
2. 缺模型元数据时用预测并集反推支持集。
3. 空 labels、NaN、越界概率被静默转成有效预测。
4. 离线 pilot 缺 `corpus_created=false`。

修复：严格模式/安全/阈值/批次哈希/帧绑定校验；支持集只来自一致模型元数据；非法输出记录 `prediction_error` 并排除分母；补齐安全字段和负对照。

## 第二轮独立复审

发现 1 个高危和 2 个中危问题：

1. fixture 感知、缺生产模型或漏评导入帧仍可通过。
2. `10**400` 直接转 float 会抛 `OverflowError`。
3. pilot 采信自报 `nn_summary`，空帧配假指标可列证据。

修复：要求生产 `uinet.pt` 非空、感知 ready 且无 fixture/mock 标记、报告覆盖全部去重导入帧和全部批次；数值转换捕获 OverflowError；审计器用 `summarize_nn(frames)` 重算并比较完整摘要。额外将融合阈值与 NN 支持类别阈值同时绑定到真实评测通过。

## 本地复核结果

- 聚焦测试：96 项通过，退出码 0；`data/reports/objective_nn_real_pilot/focused_review_fixed.log`。
- Ruff：通过；`data/reports/objective_nn_real_pilot/ruff_review_fixed.log`。
- 最新真实 pilot：`evaluation_hardened_final.json`，融合 4/4；NN 支持类别 top-1 0/3；Brier 0.397428；ECE 0.58725；开集拒识 1/1；ONNX、PT 标签来源与 OOD 工件 SHA-256 已逐帧绑定，生产对齐探针与审计独立重放 4/4 通过。
- 预审计：`passing_real_evaluations=[]`；两份 pilot 均标记 `nn_summary_recomputed=true`、`independent_evaluation=false`。

## 第三轮独立复审

发现 0 个高危和 2 个中危问题：

1. 全零 NN 概率可产生有效分类、校准和 OOD 指标。
2. 真实与 fixture 批次共存时，把发现批次数与有效真实批次数混为一谈。

修复：全零概率记录 `invalid_nn_probability` 并排除分母；`batches_seen` 统计全部发现批次，`batches` 只含有效真实批次，fixture 必须列入 excluded 并逐文件复验。新增混合批次正例与删除 fixture exclusion 的篡改负例。修复后聚焦测试和 Ruff 均通过；原始日志为 `focused_third_review_fixed.log` 与 `ruff_third_review_fixed.log`。

## 第四轮独立复审

发现 0 个高危和 2 个中危问题：

1. 生产模型身份未绑定：旧/替换的同名 ONNX、backend/version 不一致或评测后更换模型仍可能通过。
2. 缺“有真实帧但 NN 缺失、NN 无效、支持样本为 0”的端到端负覆盖。

修复：推理时绑定实际 backend 工件与 OOD 的 SHA-256，版本改为 `backend:filename:sha256`；审计器逐帧核对生产路径、backend、版本、模型/OOD 哈希和当前工件，要求整批身份一致且 OOD ready。新增模型身份缺失/伪造/替换、版本不一致、混合 backend 和 OOD 缺失负例，以及 missing_nn/invalid_nn/unsupported_nn 端到端负例。修复后聚焦 109 项与 Ruff 通过，真实 pilot 的 ONNX/OOD 身份已逐帧绑定。

## 第五轮独立复审

发现 0 个高危和 2 个中危问题：

1. ONNX 无内嵌 labels 时借用的 PT 工件哈希未纳入身份。
2. 审计仍信任报告自报身份，假 runner、非模型字节和自算哈希可自洽通过。

修复：记录 `labels_source/labels_artifact/labels_artifact_sha256`，ONNX fallback 版本追加 PT SHA-256；审计器用当前生产工件独立实例化模型/OOD，逐字段比对实际 `info()`，读取每帧图像并独立重跑 NN 输出。正例改用真实可加载的小型 checkpoint/OOD，新增伪造预测、缺身份、伪造哈希、版本不一致、替换模型/OOD 等负例。修复后 80 项聚焦测试与 Ruff 通过，真实 pilot 独立重放 4/4 通过。

## 第六轮独立复审

发现 0 个高危和 3 个中危问题：

1. `import_root` 可指向异地伪造批次，替代已审计导入。
2. 模型/OOD 加载后未在判前复核哈希，替换工件可凭旧内存通过。
3. ONNX labels 未校验 logits 维数/顺序，错配 PT 会静默误分类。

修复：只允许规范 `root/data/user_screenshot_imports`；加载后和判前复核 model/OOD/labels 工件 SHA；校验 ONNX 输出维度、运行时 logits 形状，并用确定性零输入探针比较 ONNX 与 PT 分类输出。新增非规范根、加载后替换模型/OOD、维度错配和输出错配负例。修复后 85 项聚焦、22 项 handoff 与 Ruff 通过，生产四帧独立重放 4/4。

## 第七轮独立复审

发现 0 个高危、2 个中危和 1 个低危问题：

1. 发布工件仍可能位于根外或通过 symlink/junction 替代，规范报告路径不足以阻止伪造工件。
2. ONNX 内嵌 metadata labels 跳过 PT 对齐；单零输入探针可被条件图绕过；OOD 只比较 labels，未绑定/验证 embedding。
3. 低危：先哈希后加载、报告扫描非同一快照，存在替换竞态。

修复：新增规范工件路径与 symlink/junction 拒绝；生产评测从 SHA-256 绑定的字节快照加载；ONNX metadata labels 也绑定 PT，并以零、全一、ramp、固定随机 4 个探针比较 logits 与 normalized embedding；OOD bank 必须非空且维度匹配模型 embedding；帧 bytes 与报告扫描前后复验哈希。新增根外工件、symlink、条件图、OOD 维度错配和加载中替换负例。生产 ONNX/Torch 均 `checkpoint_aligned=true`、`embedding_dim=128`、`ood=true`；真实四帧独立重放 4/4。

## 第八轮独立复审

发现 1 个高危、2 个中危和 1 个低危问题：

1. `torch.load(weights_only=False)` 反序列化审计快照，恶意 PT 可执行 pickle。
2. 四探针仍可被识别探针条件的 `If` 图绕过；同标签同维异模型 OOD 仍可通过。
3. `Path.is_junction` 与 `hashlib.file_digest` 不满足 `requires-python>=3.10`。
4. 低危：评测报告校验后替换仍可能作证据；硬链接未拒绝。

修复：checkpoint 与 labels 读取改为 `weights_only=True` 并校验 schema；真实项目审计增加固定 PT/ONNX/OOD 与 embedding head SHA-256 信任锚，有限探针仅作一致性检查；OOD 持久化并强制匹配来源 checkpoint 与 embedding head；改用 `st_file_attributes` 和分块 SHA，拒绝硬链接；报告解析/校验后复验同一 bytes。新增 pickle 不执行、错误 embedding head、硬链接、可信哈希锚和报告替换负例。生产 OOD 已绑定并保留旧工件备份；真实四帧 pilot 指标不变，独立重放 4/4。

## 第九轮独立复审

发现 1 个高危和 2 个中危问题：

1. 训练脚本仍用 `weights_only=False` 加载 `uinet_best.pt`；`--epochs 0` 会跳过训练并加载预置文件，恶意 pickle 可执行。
2. 训练先保存无绑定 OOD，再保存最终 checkpoint，导致新训练产物被推理端以“来源 checkpoint/embedding head 不匹配”拒绝，OOD 失效。
3. 生产审计先重开文件验哈希，再重开文件读快照；两次读取之间替换 ONNX 可让恶意快照自洽通过并绕过有限探针。

修复：训练入口拒绝 `epochs<1`，最优 checkpoint 统一经 `load_checkpoint(weights_only=True)`；先保存最终 `uinet.pt`，再计算 checkpoint SHA-256 与 canonical embedding head SHA-256 写入 OOD，并在报告中持久化 `model_binding`；审计新增同句柄 `fstat/read` 快照，读取后立即核对真实根 `TRUSTED_PRODUCTION_SHA256`，加载前后用同一 helper 复验。新增零轮次恶意 pickle、真实单轮训练 OOD 绑定/predictor 加载、快照读取前替换负例。首轮生产探针因 Windows `st_ctime_ns` 语义变化误拒可信工件，失败日志保留；移除该不可靠字段后 ONNX/Torch 双后端探针退出码 0。

## 第十轮独立复审

发现 1 个高危（旧版支持环境）、1 个中危和 1 个低危问题：

1. `pyproject.toml` 允许 Torch 2.1–2.5.1，其 `weights_only=True` 仍受 CVE-2025-32434 影响；当前安装 2.11 安全，但旧环境可执行恶意 checkpoint。
2. 审计产物复验后仍继续处理报告，同目录写者可在最终接受窗口替换模型/OOD。
3. 低危：现有替换测试只覆盖首次复验，未覆盖最终窗口。

修复：NN 依赖下限升至 `torch>=2.6`、`torchvision>=0.21`；新增 Windows `CreateFileW` 只读共享句柄锁，审计期间拒绝写入/删除，POSIX 使用 `flock`，锁失败返回 failed；新增依赖下限、Windows 锁语义和最终接受窗口负例。`pip install -e ".[nn]"` 与 `pip check` 均退出码 0。

## 第十一轮独立复审

发现 1 个高危、1 个中危和 1 个低危问题：

1. 高危：POSIX `flock` 只是建议锁，非协作写入/改名可穿透，生产审计不能据此宣称强制封口。
2. 中危：Windows 锁在最终报告原子落盘前释放，最后窗口仍可替换模型/OOD。
3. 低危：Torch CVE 下限只约束 `nn` extra，旧环境直接加载仍有风险。

修复：生产根在非 Windows 明确返回 failed；`audit_objective` 外层锁保持到 `_write_completion_report` 的原子 `replace` 完成；`load_checkpoint` 与 ONNX labels 读取前执行 `require_safe_torch()`，运行时拒绝 Torch<2.6；新增 POSIX 失败关闭、运行时版本门禁和报告落盘锁测试。OpenCV 5.1 导致 pHash 夹具回归，已限制 `opencv-python>=4.8,<5` 并重装 4.14.0.94，失败项恢复通过。

## 第十二轮独立复审

无高危；发现 2 个中危和 1 个低危问题：

1. 外层锁内再次调用 `audit_real_model_evaluation`，POSIX 同进程独立 `flock` 自冲突。
2. 最终只锁模型/OOD，评测报告、回执、帧仍可在落盘前替换。
3. 低危：报告写入 OSError 被误判为锁失败，可能追加重复检查并重试。

修复：模型审计新增 `lock_held` 直调 unlocked helper；完成审计先锁全部检查证据和评测报告，再收集真实语料/导入/评测 JSON 的引用文件并加锁，仅对验收帧哈希复验；`_verify_check_evidence` 在落盘前复验；写入错误不再被捕获为锁失败。新增嵌套锁绕过、报告/帧锁、篡改帧哈希负例。真实根预审计 `lock_error=null`，8 份 pilot 正常重算。

## 第十三轮独立复审

静态复审发现 2 个高危、2 个中危和 1 个低危：

1. 高危：锁集冻结后模型审计再次 `rglob`，竞争者可在间隙新增合法评测并以未加锁状态进入 passing。
2. 高危：corpus manifest 未入锁，引用漏 `jsonl_path/dataset_path/report`，不递归解析 preflight/manifest，根外或重解析点证据可跳锁；证据图未闭包。
3. 中危：`lock_held` 是外部可传布尔，可无锁放行，测试只覆盖 mock。
4. 中危：已有 `data/reports/*evaluation*.json` 输出会自锁，首次 `replace` 失败；报告写 OSError 穿过 `yield` 被误判为证据失败。
5. 低危：Windows 锁负例只测 write/unlink，未测真实原子替换。

修复：新增 `_evaluation_report_paths` 冻结候选集并在锁后拒绝漂移；模型审计只消费冻结列表。新增 `_validate_evidence_path/_expand_evidence_path`，对根外、symlink/junction/reparse、硬链接、缺失、空文件 fail closed；递归解析 JSON，覆盖 manifest/jsonl/dataset/report/receipt/preflight，按路径键精确绑定哈希。`lock_held` 改为 ContextVar 私有对象令牌，只有锁上下文可颁发。锁集排除 output/tmp，报告写 OSError 不再被捕获为证据失败。新增候选漂移、递归 JSONL/dataset、根外引用、伪令牌、输出自锁和原子替换负例。

真实根预览曾暴露两类误绑：历史 fixture manifest 不应进入锁闭包，帧对象的 `manifest+sha256` 是帧哈希而非 manifest 哈希。修复为只锁定实际贡献有效真实记录的 manifest，manifest 仅接受 `manifest_sha256`，其文件哈希由 check evidence 复验。最终预览 `lock_error=null`、8 份 pilot 正常重算，仍为 `not_complete`。round14 快照 manifest SHA-256 `4c75979870d084e7dba6e95ccec7993d06ae91441d4340421f5bbba901e20b47`。

## 第十四轮独立复审

无高危；发现 3 个中危：

1. 锁令牌只校验对象身份，未绑定根、模型工件哈希和候选集指纹。
2. 加锁后、报告写入前未再次扫描评测候选集；现有候选漂移测试仍预期 passed。
3. 只检查路径末级，dataset 展开的 JSON/JSONL 内容不继续遍历，父级 junction 可漏验。

修复：令牌改为冻结 dataclass，绑定根、模型路径/哈希、候选路径/哈希，调用时逐项核对；直接模型审计和最终接受窗口均在评测后复扫候选集，漂移即 failed；路径校验逐级拒绝 symlink/reparse，dataset 展开的 JSON/JSONL 入队递归解析。新增跨根令牌、评测后漂移、父级 junction、dataset 嵌套根外引用负例。真实根预览 `lock_error=null`、8 pilot。round15 快照 manifest SHA-256 `c390ae63d300990631e47f1885e26efcef9841a03bf551c604c9b2eddae7bf22`。

## 第十五轮独立复审

无高危；发现 1 个中危：回执 `queue_manifest` 与导入 JSONL `meta.decisions_path` 未入路径键，最终锁运行期间仍可改写人工决定/候选队列，而回执哈希不变。另有低危建议补模型指纹篡改和同路径内容漂移测试。

修复：新增 `queue_manifest/decisions_path` 路径键与 `queue_manifest_sha256/decisions_sha256` 映射；decisions JSONL 入队递归锁定；新增锁内改写 queue/decisions 负例。真实根预览 `lock_error=null`、8 pilot。round16 快照 manifest SHA-256 `703b5ddb43eab0ed3213366ad4ba3a9022bea9e46b8967abb4f389b933b67436`。

## 第十六轮独立复核

无高危；发现 1 个中危：`queue_manifest/decisions_path` 已加入路径键，但漏入 `hash_keys`，新增哈希映射不生效。低危：decisions JSONL 未含嵌套 queue，且缺错误哈希负例。

修复：将两个路径键加入 `hash_keys`；decisions JSONL 内嵌 queue_manifest/queue_manifest_sha256；新增错误 queue 哈希拒绝负例。

## 第十七轮独立复核

无高危、无中危、无低危；原 3 项关闭。错误 queue 哈希应拒绝，decisions 内嵌 queue 应递归加锁。round17 快照 manifest SHA-256 `a62ea0b76dc57c886587f7175a08ee994965e5493a000394590eead79847eef2`。最终全量回归 `full_pytest_final7`：1544 collected、1537 passed、7 skipped、0 failed，退出码 0，耗时 189.214s。
