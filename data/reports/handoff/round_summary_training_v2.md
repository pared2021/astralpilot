# 加长训练收敛验证与混合结果固化轮

【本轮任务】

本轮假设：v1 负结果主因是 8 epochs 从头训练不足（非 OOD holdout，v1 标签含 world/mail）；加长到 30 epochs 应改善 world 识别。最小功能是有界 30-epoch 训练→真实帧探针→改善且不遗忘才发布。材料为 data/dataset + 真实 JSONL、UiNetPredictor；成功判据是 world 识别改善且 mail/map 不遗忘；失败判据是混合/负向则不部署。独立验证采用冻结真实帧探针、生产模型哈希比对。

【步骤1：编码实现】

技术选型：复用 astralpilot train CLI（30 epochs）与 evaluate_new_model_probe 探针；不新增依赖。
最小基线：30 epochs 有界训练→探针对比 v1/生产→净改善才发布。

- 训练：astralpilot train --data data/dataset --jsonl mail_a mail_b live_map_world --jsonl-out data/jsonl_import_real_v2 --out data/models_real_finetune_v2 --epochs 30 --device cuda。
- 探针：UiNetPredictor(torch) 对 world×4/mail/map 真实帧。

依赖及安装命令：

```bash
python -m pip install -e .
```

复现命令：

```bash
python -m astralpilot.cli train --data "D:/xiix/data/dataset" --jsonl "D:/xiix/data/real_jsonl/live_map_world.jsonl" --jsonl-out "D:/xiix/data/jsonl_import_real_v2" --out "D:/xiix/data/models_real_finetune_v2" --epochs 30 --device cuda
python scripts/evaluate_new_model_probe.py data/models_real_finetune_v2/uinet_best.pt
```

预期：world top1 改善且 mail/map 不遗忘；否则不部署。
外部成功判据：world 识别≥3/4 且 mail/map NN 正确，OOD 绑定一致，净改善发布。
外部失败判据：mail/map 遗忘（→battle/unknown）则不部署，保留生产模型。

【步骤2：运行验证】

实测结果：

- v1 根因修正：v1 模型标签含 world/mail（21 类，仅 3 类留出），崩溃非 holdout 而是 8 epochs 不足。
- v2（30 epochs）探针：world top1=world 3/4（smart_00/04/09 conf 0.698/0.688/0.694；frame_42 仍→battle 0.903）；mail→battle(0.75)；map→unknown(0.919)。
- 结论：**混合结果**——world 显著改善（v1 0/4→v2 3/4），但 mail/map NN 遗忘。净效果非明确改善。
- 决策：不部署 v2（会损害 mail/map）；生产模型 assets/models/uinet.pt（e03dde9f）保留；v2 隔离于 data/models_real_finetune_v2。
- val 覆盖门警告 val 缺 daily_reward/sign_in。

输入、输出与 SHA-256：

- v2 探针 data/reports/new_model_v2_eval_probe.json；v2 模型 sha256 见报告。
- 生产模型 sha256 e03dde9f6ea58ed6…（未变）。

独立验证：冻结真实帧探针对比 v1/生产；生产模型哈希确认未部署；混合结果与隔离保留。

【步骤3：结果自评】

评分：**6.5/10**，仅评价加长训练验证（混合结果但定位清晰）。

- 功能跑通：7/10。30-epoch 训练与探针跑通，world 改善。
- 稳定性：6/10。mail/map 遗忘；OOD 未绑定。
- 可复用性：7/10。证实训练方向可行（world 可学习），需平衡训练/回放防遗忘 + OOD 拟合。
- 错误闭环：7/10。v1 根因修正（不足而非 holdout）、v2 混合结果、拒绝部署均记录。

证据支持：world 可经训练识别（3/4，conf 0.69）；训练方向可行；生产模型未受影响。
证据不支持：mail/map NN 改善、净模型改善、可部署、real_model_evaluation 通过或总目标完成。

【步骤4：修正迭代】

1. **失败现象。** v2 world 改善但 mail→battle、map→unknown（遗忘）。
2. **根因。** 从头训练 + 真实帧占比低（26/2186）+ 30 epochs 仍不足平衡；合成类遗忘；OOD 未绑定源 checkpoint。
3. **修正.** 拒绝部署混合模型；保留生产模型。正确路径需从生产模型微调 + 合成回放防遗忘 + 配套 OOD 拟合 + 更多独立真实样本。
4. **二次运行.** 生产模型哈希确认未变；混合结果固化。

未淘汰训练方向（world 可学习已证实）；淘汰从头训练配置；保留正负证据。

【本轮最终结果】

- 本轮功能：**训练执行，world 改善但整体混合**；合规拒绝部署，生产模型保留。
- 总目标：**未完成**（not_complete）；real_model_evaluation 仍缺；覆盖仍 1/8。
- 下一最小动作：从生产模型微调 + 合成回放 + OOD 拟合的受控训练（需更多独立真实样本）；或接受 1/8 固化。
- 恢复方式：/goal resume 后先跑 recovery.verify_command；训练须防遗忘 + OOD 绑定 + 净改善才发布。