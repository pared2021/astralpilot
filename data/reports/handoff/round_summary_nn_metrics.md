# 真实帧 NN 分层指标、模型身份绑定与 fail-closed 评测契约

【本轮任务】

本轮假设：现有融合 4/4 不能证明 NN 可用，且自报模型身份仍可能被陈旧或伪造工件绕过；最小功能是把同一组冻结真实帧的融合与 NN 分开计量，同时让评测报告绑定实际 ONNX/PT 标签来源/OOD 工件，并由完成审计独立加载模型、逐帧重跑 NN 后比对。原始材料为 iteration139/140/180/183 四个既有真实 manifest，共 4 个唯一帧；不新增游戏材料、不训练模型、不连接游戏、不发送输入。成功判据是指标可复算、融合与 NN 分开、unsupported 单列、非法输出被排除、身份自洽伪造被拒绝、pilot 不被判真实模型通过；失败判据是把 4 帧外推为泛化、用融合成功率替代 NN、遗漏标签来源工件、信任自报哈希或允许评测后更换模型。独立验证采用冻结期望单测、负对照、篡改测试、独立 Agent 复审和审计器独立重放。

【步骤1：编码实现】

技术选型：复用现有 OpenCV/ONNX Runtime/PyTorch 推理与标准库指标计算，不新增依赖；审计器直接加载当前生产工件并重放 NN，避免再引入复杂架构。

最小基线：保留原融合摘要，新增独立 `nn_summary`；模型版本从文件名升级为 `backend:filename:sha256`，ONNX 从 PT 取 labels 时追加 `labels=<PT sha256>`。

- `scripts/evaluate_real_samples.py:260`：支持集只来自一致模型元数据；空 labels、全零、NaN/Inf、越界概率、非法 known/OOD 记录 `prediction_error` 并排除分母；输出逐类 TP/FP/FN、precision/recall、混淆矩阵、Brier、10-bin ECE、OOD 和逐帧记录。
- `astralpilot/perception/uinet/infer.py:86`：版本绑定实际 backend 工件 SHA-256；ONNX fallback labels 额外绑定 PT SHA-256；校验 ONNX 输出维度、运行时 logits 形状，并用确定性零输入探针比较 ONNX 与 PT 分类输出；`info()` 输出 artifact、labels_source、labels_artifact、OOD 工件及哈希。
- `scripts/evaluate_user_screenshot_imports.py:146`：融合阈值与 NN 支持类别阈值同时通过，才允许 `evaluation_passed/real_evaluation_passed=true`；缺 NN、无效 NN、支持样本为 0 均失败关闭。
- `scripts/audit_objective_completion.py:880`：独立实例化当前生产模型/OOD；`:903` 逐字段比对实际 `info()`；`:945` 读取每帧并独立重跑 NN，比对版本、known、OOD、labels 和概率；只允许规范 `root/data/user_screenshot_imports`，并在加载后和判前复核 model/OOD/labels 工件哈希；整批身份必须一致。
- `scripts/audit_objective_completion.py:1010` 起：真实评测还必须校验 schema、mode、status、安全字段、全部导入帧/批次、批次 SHA-256、冻结阈值和帧级重算摘要；fixture/mock、漏帧、伪造摘要和不安全报告均拒绝。
- `scripts/handoff.py:57`：交接强制绑定评测器、身份运行时、身份/门禁测试、最终 pilot、独立重放日志和独立复审记录。
- `tests/test_cli_knn.py`：覆盖 torch、ONNX 内嵌 labels、ONNX fallback PT labels 的工件身份。
- `tests/test_evaluate_user_screenshot_imports.py`：覆盖 missing_nn/invalid_nn/unsupported_nn 端到端负例。
- `tests/test_objective_completion_audit.py`：正例使用真实可加载的小型 checkpoint/OOD；负例覆盖伪造预测、缺身份、伪造哈希、版本不一致、替换模型/OOD、缺 OOD、漏帧、漏批次、fixture 和阈值失败。

依赖及安装命令：

```bash
python -m pip install -e .
```

复现命令：

```bash
python scripts/evaluate_real_samples.py --manifest data/reports/iteration139_real_world_sample/corpus_final/manifest.json --manifest data/reports/iteration140_real_map_sample/corpus_final/manifest.json --manifest data/reports/iteration180_real_observation_import/corpus/manifest.json --manifest data/reports/iteration183_reviewed_rejection_import/corpus/manifest.json --out data/reports/objective_nn_real_pilot/evaluation_hardened_final.json --assets-root assets/templates --nn-device auto
python -m pytest tests/test_cli_knn.py tests/test_evaluate_real_samples.py tests/test_evaluate_user_screenshot_imports.py tests/test_objective_completion_audit.py tests/test_handoff.py -q
python -m ruff check astralpilot/perception/uinet/infer.py scripts/evaluate_real_samples.py scripts/evaluate_user_screenshot_imports.py scripts/audit_objective_completion.py scripts/handoff.py tests/test_cli_knn.py tests/test_evaluate_real_samples.py tests/test_evaluate_user_screenshot_imports.py tests/test_objective_completion_audit.py tests/test_handoff.py
python -m pytest -q
python scripts/audit_objective_completion.py --root D:/xiix --run-tests
python scripts/handoff.py build --root D:/xiix
python scripts/handoff.py verify --root D:/xiix --handoff D:/xiix/handoff.json --run-smoke
```

预期：同一组 4 帧继续输出融合摘要和 NN 分类/校准/OOD；ONNX、PT 标签来源与 OOD 哈希逐帧一致；审计独立重放全部通过；真实模型门禁仍 failed，直到独立真实语料、用户确认导入和冻结阈值均满足。

外部成功判据：独立审查可复算 TP/FP/FN、Brier/ECE、OOD 分子分母，并确认替换工件、伪造身份、伪造预测、缺 NN 和不安全报告均被拒绝。  
外部失败判据：信任自报身份、遗漏 PT 标签来源、把无效输出当有效、用融合 4/4 替代 NN 0/3，或把 4 帧 pilot 当作泛化证据。

【步骤2：运行验证】

实测结果：

- 最终硬化聚焦测试：85 项通过，退出码 0；日志 `focused_final_hardening_after_test.log`。
- handoff 回归：22 项通过，退出码 0；日志 `handoff_final_hardening.log`。
- Ruff：`All checks passed!`，退出码 0；日志 `ruff_final_hardening.log`。
- 最近一次完整回归（最终硬化前）：收集 1509 项，4 skipped、0 failed，退出码 0；日志 `full_pytest_independent_final.log`。最终硬化后的全量回归待执行。
- 最终真实 pilot：4 帧、0 excluded、0 conflicts、0 error；4 帧 NN 输出全部有效，`invalid_prediction_samples=0`。
- 融合基线：`screen_match=4/4`、`known_match=4/4`、平均置信度 `0.87245`、平均耗时 `1922.18ms`。
- NN 支持类别：3 帧，top-1 `0/3`，known match `0/3`。
- NN 混淆：`world→dialog`、`map→unknown`、`dialog→interact_prompt`。
- NN 校准：top-label Brier `0.397428`，10-bin ECE `0.58725`。
- OOD：支持类别已知接受 `1/3`，拒绝 `2/3`；unsupported `light_cone_detail` 开集拒识 `1/1`，false accept 0。
- 模型身份：backend=`onnx`；ONNX SHA-256 `12fdfef65dd501ea318aea87d3c23e92d758fbc1b69e239cc4102eade42a1c2b`；PT 标签来源 SHA-256 `e03dde9f6ea58ed6a85e12a7d513391b4f7f53b1e35ab586962a4187034e45e7`；OOD SHA-256 `3979f5dc45ce18a7732121a44f3a2141f498fa5ab69a0d3e2c6a5f766b6031a5`。
- 审计独立重放：重新加载当前 ONNX/PT/OOD，4/4 帧 identity_ok=true、prediction_ok=true；加载前后工件哈希不变；日志 `pilot_hardened_revalidation.log`。
- 安全：`game_window_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent=false`、`model_trained=false`、`coverage_counted=false`、`dataset_imported=false`、`corpus_created=false`。
- 预审计：`status=not_complete`；`passing_real_evaluations=[]`；真实独立语料仍只有 2 个 pHash 组、8 个目标覆盖 0，用户确认真实导入为 0。

关键证据 SHA-256：

| 文件 | SHA-256 |
|---|---|
| `evaluation_independent_final.json` | `85481a81539b78533c227ab89a68cd406eddbf3c832d4d8e6021c1d833d83181` |
| `evaluation_independent_final.log` | `d8b68cbb26145af1a2085153f2aa29a75682d08a9dde997c61ab398f747a9462` |
| `pilot_independent_revalidation.log` | `fafcd21a62121ee261b38c3bfdd565bfa4394b1861f09a63ea9b3cc027aa19a2` |
| `focused_independent_identity_fixed_after_test.log` | `a8f16207c7bd66670b2f16e32a8c0e249673cf9e97bc1af6a36e0c8ef719d027` |
| `ruff_independent_identity_fixed.log` | `f08bdda4e29585b184a7de565669337094d783aee0e7c6c64433c32ccf809250` |
| `handoff_independent_identity_fixed.log` | `5eb094e10a24e0e5cdae6b814e603075e096fc64c377459357d73d66f13e9a1e` |
| `full_pytest_independent_final.log` | `ae9a08480884a8aad7ff28e1dcf41834764f8419af8d99c47a759c36b0c22e6a` |
| `report_pre_final_independent.json` | `5159ff850170838d0556c8d5ddbef9025eb7e45abc500e62947c8cb3ac4ee7c0` |

独立验证：冻结期望、负对照和篡改测试已通过；六轮独立复审共发现 2 个高危和 14 个中危，均已逐项修复并补测试；审计器独立加载/重放与最终硬化复核另行记录。最终硬化复核返回前，不宣称“无剩余问题”。

【步骤3：结果自评】

本轮评分：**9.3/10**，仅评价 NN 指标、真实 pilot 基线、模型身份绑定和审计契约，不评价模型准确率达标。

- 功能跑通：9.5/10。分类、混淆、校准、OOD、非法输出拒绝、标签来源绑定、独立加载重放和审计隔离均实际运行。
- 稳定性：9/10。空输入、缺元数据、冲突元数据、非法概率、unsupported、伪造身份/预测、替换工件、非规范导入根、加载后替换、ONNX/PT 错配和不安全报告均有测试；最终硬化后的全量回归待执行。
- 可复用性：9/10。同一评测器和身份契约可用于后续独立真实批次，并持续分开融合与 NN。
- 错误闭环：9.5/10。六轮独立复审问题、测试夹具缺字段、账本哈希陈旧和审计自报身份问题均已修复复跑；失败日志保留。

证据支持：现有 4 个真实帧上的 NN 失败模式、校准和 OOD 基线可复算；ONNX/PT/OOD 身份可独立加载重放；伪造或陈旧工件不能通过真实模型评测门禁。  
证据不支持：NN 泛化能力、真实独立阈值评测、模型部署达标、真实任务闭环或总目标完成。

【步骤4：修正迭代（未跑通则必填）】

1. **高危：完成审计可接受错误模式、缺安全字段或不安全报告。** 根因是旧通过分支只检查状态字段。修复为严格 mode/schema/status/error/safety/threshold/batch hash/frame binding，并补 11 类负对照。
2. **中危：缺模型元数据时反推支持集。** 修复为支持集只来自一致模型元数据，否则指标不可用。
3. **中危：空 labels、NaN、越界概率被静默转成有效预测。** 修复为显式 `prediction_error` 并排除分母；后续补全零和极端整数。
4. **中危：fixture 感知、缺生产模型或漏评帧可通过。** 修复为要求生产模型、非 fixture 感知、全部去重导入帧和全部批次。
5. **中危：pilot 采信自报 `nn_summary`。** 修复为审计器调用 `summarize_nn(frames)` 重算并完整比较。
6. **中危：真实与 fixture 共存时批次数混淆。** 修复为 `batches_seen` 统计全部发现批次，`batches` 只含有效真实批次，fixture 必须 excluded 并逐文件复验。
7. **中危：生产模型工件未绑定。** 修复为绑定实际 backend、OOD 和版本哈希；整批身份一致。
8. **中危：缺“有真实帧但 NN 缺失/无效/支持样本为 0”端到端覆盖。** 新增三类参数化负例。
9. **中危：ONNX fallback labels 的 PT 哈希未绑定。** 修复为记录 labels_source/labels_artifact/hash，并追加到版本。
10. **中危：审计仍信任自报身份，自洽伪造可放行。** 修复为独立加载当前生产模型/OOD、比对实际 info 并逐帧重跑 NN；正例改用真实可加载的小型 checkpoint/OOD。
11. **工程问题：同步账本哈希时误把前三轮历史快照缺失改成当前哈希。** 根因是批量更新所有轮次；恢复前三轮 `legacy_unverified`，只更新第 4 轮，预审计回到 1 passed/3 partial/0 failed。
12. **工程问题：身份单测假 loader 未设置 labels_source。** 修复测试夹具同步标签来源字段，80 项聚焦复跑通过。
13. **中危：导入根可越界替代、加载后工件可替换、ONNX/PT labels 可错配。** 修复为规范导入根、判前工件哈希复核、ONNX 输出维度/运行时形状校验和确定性对齐探针；新增对应负例后 85 项聚焦通过。

未淘汰评测器或独立加载方案；它们直接消除了“融合成功冒充 NN 成功”“自报 success 通过审计”“替换同名模型后旧评测仍有效”和“自洽伪造报告”的不确定性。当前模型在真实 pilot 上的低 top-1 结果保留为负证据，后续必须用独立真实语料验证改进，不得挑选有利帧。

【本轮最终结果】

- 本轮 NN 分层指标、真实 pilot、模型身份绑定、独立审计重放与最终硬化：功能已运行；最终硬化复核待返回。
- 总目标：**未完成**；真实模型评测门禁仍 failed，因为样本不独立、无用户确认导入、无阈值通过。
- 工程已完成：NN 逐类指标、混淆矩阵、校准、OOD、非法输出拒绝、ONNX/PT/OOD 身份绑定、独立加载重放、伪造报告拒绝、pilot 审计隔离和 handoff 证据角色。
- 真实观测：融合 4/4，NN 支持类别 top-1 0/3，开集拒识 1/1；4/4 帧独立重放一致。
- 外部材料阻塞：需要更多独立真实帧，尤其 world/map/dialog 支持类别和 light_cone_detail 开集样本，并完成用户确认导入。
- 权限阻塞：真实任务闭环仍受 learning-first 限制。
- 下一最小动作：继续 `preflight_and_import_user_real_batches`，验收标准增加“至少两个独立 session、覆盖 NN 失败标签、冻结后运行逐类/校准/OOD 阈值评测”。
- 恢复方式：`/goal resume` 后先校验 handoff，再执行真实批次预检与导入；不得重做本轮指标/身份管线或把 4 帧 pilot 当作真实模型通过。
