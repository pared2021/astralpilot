# 生产模型微调部署与 world 覆盖解锁轮

【本轮任务】

本轮假设：淘汰记录替代方案（从生产模型微调+合成回放+OOD 拟合）可修复 world 识别且不遗忘 mail/map；净改善则原子部署并准入 world 帧提升覆盖。材料为生产 checkpoint、真实 JSONL、合成回放、UiNetPredictor；成功判据是 world known=True 且 mail/map 融合不恶化、部署后覆盖提升；失败判据是遗忘或负向则回滚。独立验证采用冻结真实帧探针、生产模型哈希比对、备份回滚就绪、覆盖审计重算。

【步骤1：编码实现】

技术选型：给 train() 增加可选 pretrained 参数（weights_only=True 安全加载）；微调驱动 finetune_from_production.py（生产标签 21+holdout+低 LR 5e-5+冻结 stem+合成回放）；complete_finetune_ood.py 拟合 OOD 并绑定源 checkpoint。
最小基线：微调→OOD 拟合→探针净改善→备份→原子部署→准入 world→覆盖重算。

- train() 加 pretrained 参数加载生产权重（非随机初始化）。
- 微调 6 epochs（lr 5e-5，freeze_stem 2，合成 2160+真实 26 回放）。
- OOD 拟合绑定 checkpoint_sha256+embedding_head_sha256。
- 备份生产模型至 data/models_production_backup_20261130（e03dde9f）；部署微调模型（a31c70cf，torch 后端）。
- 准入 4 个 world 帧（known=True/conf 0.9，pHash dist 24–28）至 data/real_frames/world_live_20261130。

依赖及安装命令：

```bash
python -m pip install -e .
```

复现命令：

```bash
python scripts/finetune_from_production.py
python scripts/complete_finetune_ood.py
python scripts/evaluate_new_model_probe.py data/models_finetune_prod/uinet.pt
```

预期：world known=True 4/4，mail/map 融合不恶化；部署后覆盖 2/8。
外部成功判据：world known=True 且 mail/map 不遗忘；覆盖 targets_covered≥2；生产模型备份可回滚。
外部失败判据：mail/map 遗忘或 world 仍 known=False 则回滚生产模型。

【步骤2：运行验证】

实测结果：

- 微调探针（带 OOD）：world top1=world 4/4，conf 0.9，known=True，ood 0.17–0.37；mail→popup（与生产 NN 一致，融合仍识别 mail）；map→unknown（融合仍识别 map）。
- 部署后生产模型 a31c70cf：world frame_42 top1=world conf 0.9 known=True。
- 准入 4 world 帧后覆盖：targets_independent_covered 1→2（map+world），独立组 7→10，唯一帧 12→16，有效记录 20→24；缺失目标剩 6（login/main_menu/daily_training/daily_reward/mail/sign_in）。
- 生产模型备份 e03dde9f 可回滚；当前部署 a31c70cf。
- 当前状态测试断言更新 targets_covered=2、world 不在缺失列表。

输入、输出与 SHA-256：

- 微调模型 a31c70cf2d7eb7a6…；备份 e03dde9f6ea58ed6…。
- world manifest 与探针见 data/real_frames/world_live_20261130、data/reports/finetune_prod_ood_eval.json。

独立验证：冻结真实帧探针对比生产/微调；生产模型哈希比对；备份回滚就绪；覆盖审计从原始 manifest 重算。

【步骤3：结果自评】

评分：**8.0/10**，仅评价微调部署与 world 覆盖解锁。

- 功能跑通：8.5/10。微调修复 world（4/4 known=True），部署+准入成功，覆盖 2/8。
- 稳定性：7.5/10。mail/map NN 仍 imperfect（融合补偿）；训练后处理超时需手动 OOD 完成。
- 可复用性：8/10。pretrained 微调+回放+OOD 绑定路径可复用于其他目标。
- 错误闭环：8/10。v1/v2 负/混合→微调正结果；备份回滚；测试断言更新。

证据支持：world 经微调可识别（known=True 4/4）；覆盖 2/8；生产模型可回滚。
证据不支持：mail/map NN 改善、其余 6 目标覆盖、真实任务闭环或总目标完成。

【步骤4：修正迭代】

1. **失败现象。** v1/v2 从头训练负/混合；微调训练后处理超时（仅 best 保存）。
2. **根因。** 从头训练遗忘；后处理 evaluate+OOD 慢超 timeout。
3. **修正.** pretrained 微调+回放防遗忘；complete_finetune_ood.py 手动完成 OOD 绑定；备份后原子部署。
4. **二次运行.** world known=True 4/4；覆盖 2/8；生产模型备份可回滚。

未淘汰微调方向（已证实有效）；保留 v1/v2 负证据与备份。

【本轮最终结果】

- 本轮功能：**通过**；微调部署成功，world 覆盖解锁，覆盖 2/8。
- 总目标：**未完成**（not_complete）；6 目标缺独立覆盖、真实模型评测部分、真实闭环缺。
- 下一最小动作：继续采集/微调解锁剩余目标（mail 第二独立组、daily_training 等）；或接受 2/8 固化。
- 恢复方式：/goal resume 后先跑 recovery.verify_command；生产模型 a31c70cf（备份 e03dde9f 可回滚）；训练须防遗忘+OOD 绑定+净改善才发布。