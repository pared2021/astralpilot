# 受控训练尝试与负结果固化轮

【本轮任务】

本轮假设：用户授权受控训练后，用已准入真实帧（mail 6/map 4/world 16）+ 合成基础训练 NN 可提升 world 识别并推进 real_model_evaluation；最小功能是有界训练（8 epochs）→评估→改善才原子发布。材料为 data/dataset 合成基础、真实 JSONL、UiNetPredictor；成功判据是新模型真实帧识别改善且可发布；失败判据是新模型更差则拒绝发布并保留生产模型。独立验证采用冻结真实帧探针、生产模型哈希比对、负结果保留。

【步骤1：编码实现】

技术选型：复用 astralpilot train CLI（合成基础 + JSONL 导入）与 UiNetPredictor 离线评估；不新增依赖。
最小基线：先 8 epochs 有界训练→真实帧探针评估→改善才发布，不直接部署。

- 构建 data/real_jsonl/live_map_world.jsonl（map 4 + world 16，视检确认标签）。
- 训练：astralpilot train --data data/dataset --jsonl mail_a mail_b live_map_world --jsonl-out data/jsonl_import_real --out data/models_real_finetune --epochs 8 --device cuda。
- 评估：UiNetPredictor(torch 后端) 对 world/mail/map 真实帧探针。

依赖及安装命令：

```bash
python -m pip install -e .
```

复现命令：

```bash
python -m astralpilot.cli train --data "D:/xiix/data/dataset" --jsonl "D:/xiix/data/real_jsonl/live_map_world.jsonl" --jsonl-out "D:/xiix/data/jsonl_import_real" --out "D:/xiix/data/models_real_finetune" --epochs 8 --device cuda
```

预期：新模型 world top1 改善、mail NN 正确；否则拒绝发布。
外部成功判据：新模型真实帧识别优于生产模型且 OOD 绑定一致，原子发布。
外部失败判据：新模型更差（world→battle 等）则不发布，保留生产模型，记录负结果。

【步骤2：运行验证】

实测结果：

- 训练产出 data/models_real_finetune/uinet_best.pt（31MB）；val 覆盖门警告 val 缺 daily_reward/sign_in。
- 新模型探针（with_ood=False）：world→battle(0.996/0.623/0.621/0.620)，mail→battle(0.941)，map→unknown(0.98)；world top1=world 0/4。
- 结论：**负结果**，新模型显著更差（生产模型 mail 融合 6/6、world screen=world）。
- 决策：不接受/不部署；坏模型隔离于 data/models_real_finetune；生产模型 assets/models/uinet.pt 哈希 e03dde9f6ea58ed6… 未变。
- OOD 绑定：新模型 OOD 未绑定源 checkpoint embedding head（ValueError），需配套 OOD bank（通用 CLI 未产出）。

输入、输出与 SHA-256：

- 新模型 sha256 与探针见 data/reports/controlled_training_negative_result.json、new_model_eval_probe.json。
- 生产模型 sha256 e03dde9f6ea58ed6…（未变）。

独立验证：冻结真实帧探针对比；生产模型哈希比对确认未部署；负结果与坏模型保留不删除。

【步骤3：结果自评】

评分：**6.0/10**，仅评价受控训练尝试（负结果但流程合规）。

- 功能跑通：7/10。训练与评估跑通，但模型质量负向。
- 稳定性：6/10。通用 CLI 8 epochs 崩溃；OOD 未绑定。
- 可复用性：6/10。负结果与隔离机制可复用；正确路径需 gated 管线 + 更多真实数据。
- 错误闭环：7/10。负结果定位、拒绝发布、生产模型保留均记录。

证据支持：训练尝试真实执行；负结果客观；生产模型未受影响。
证据不支持：world 识别改善、real_model_evaluation 通过、新模型可部署或总目标完成。

【步骤4：修正迭代】

1. **失败现象。** 新模型 world→battle(0.996)、mail→battle、map→unknown，world top1 0/4。
2. **根因。** 通用 CLI 8 epochs 在 26 真实 + 2160 合成上崩溃（真实帧过少/epoch 不足/标签失衡）；OOD 未绑定源 checkpoint。
3. **修正.** 拒绝发布负向模型；保留生产模型；记录负结果。正确路径需 gated train_user_screenshot_model（含 OOD 拟合）+ 更多独立真实样本，但其 preflight 被覆盖门阻塞。
4. **二次运行.** 生产模型哈希确认未变；负结果固化。

未淘汰训练方向；淘汰本次通用 CLI 8-epoch 配置；保留负证据。

【本轮最终结果】

- 本轮功能：**训练执行但质量负向**；合规拒绝发布，生产模型保留。
- 总目标：**未完成**（not_complete）；real_model_evaluation 仍缺；覆盖仍 1/8。
- 下一最小动作：获取更多独立真实样本（尤其 world）经 gated 管线训练；或接受 1/8 固化恢复。
- 恢复方式：/goal resume 后先跑 recovery.verify_command；训练须 gated 管线 + OOD 绑定 + 改善才发布。