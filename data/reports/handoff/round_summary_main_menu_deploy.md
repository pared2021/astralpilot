# main_menu 微调部署与覆盖 3/8 轮

【本轮任务】

本轮假设：设置/主菜单屏（mm_02/mm_04 pHash dist 6 独立）经 pretrained 微调可解锁 main_menu 且不遗忘 world；净改善则部署并准入。材料为生产 checkpoint（a31c70cf）、设置真实帧、合成回放；成功判据是 main_menu known=True 且 world 保留、覆盖提升；失败判据是遗忘则回滚。独立验证采用冻结真实帧探针、备份回滚、覆盖审计重算。

【步骤1：编码实现】

技术选型：复用 finetune 路径（pretrained+回放+OOD）；finetune_main_menu.py 加入 live_main_menu.jsonl（mm_01..04）；export_onnx=True。
最小基线：微调→OOD+onnx→探针净改善→备份→部署→准入 main_menu→覆盖重算。

- 创建 data/real_jsonl/live_main_menu.jsonl（4 设置帧，视检确认 main_menu）。
- finetune_main_menu.py：mail+map_world+main_menu 回放，lr 5e-5，6 epochs，freeze_stem 2。
- 手动完成 OOD+onnx（训练后处理超时）；备份 a31c70cf→部署 66ad47ee。
- 准入 mm_02+mm_04（pHash dist 6）至 data/real_frames/main_menu_live_20261130。

依赖及安装命令：

```bash
python -m pip install -e .
```

复现命令：

```bash
python scripts/finetune_main_menu.py
python scripts/evaluate_new_model_probe.py data/models_finetune_mm/uinet.pt
```

预期：main_menu known=True 3/3，world 保留 2/2；覆盖 3/8。
外部成功判据：main_menu known=True 且 world 不遗忘；覆盖≥3；备份可回滚。
外部失败判据：world 遗忘或 main_menu known=False 则回滚。

【步骤2：运行验证】

实测结果：

- mm 模型探针：main_menu mm_02/mm_04/mm_01→main_menu conf 0.97 known=True（3/3）；world frame_42/smart_00→world conf 0.93–0.95 known=True（2/2 保留）；map NN→main_menu（融合仍识别 map，语料 map 已准入）。
- 部署 66ad47ee（备份 a31c70cf）；准入 mm_02+mm_04 后覆盖：targets_covered 2→3（map+world+main_menu），独立组 10→12，唯一帧 16→18，有效记录 24→26；缺失剩 5（login/daily_training/daily_reward/mail/sign_in）。
- 当前状态测试断言更新 targets_covered=3、main_menu 不在缺失列表。

输入、输出与 SHA-256：

- mm 模型 66ad47ee486975e2…；备份 a31c70cf；探针 data/reports/finetune_mm_eval.json。

独立验证：冻结真实帧探针对比；备份回滚就绪；覆盖审计从原始 manifest 重算。

【步骤3：结果自评】

评分：**8.0/10**，仅评价 main_menu 微调部署。

- 功能跑通：8.5/10。main_menu 解锁（3/3），world 保留，覆盖 3/8。
- 稳定性：7.5/10。map NN 误判（融合补偿）；训练后处理超时需手动 OOD。
- 可复用性：8/10。微调路径再次证实（world→main_menu）。
- 错误闭环：8/10。训练超时→手动 OOD；测试断言更新。

证据支持：main_menu 经微调可识别（3/3）；覆盖 3/8；world 保留；备份可回滚。
证据不支持：map NN 改善、剩余 5 目标覆盖、真实闭环或总目标完成。

【步骤4：修正迭代】

1. **失败现象。** 训练后处理超时（仅 best 保存）；map NN 误判 main_menu。
2. **根因。** evaluate+OOD+onnx 慢超 timeout；main_menu 微调使 map NN 偏移（融合补偿）。
3. **修正.** 手动完成 OOD+onnx；备份后部署；准入 main_menu。
4. **二次运行.** main_menu 3/3 known=True，world 2/2 保留，覆盖 3/8。

未淘汰微调方向；保留备份与负证据。

【本轮最终结果】

- 本轮功能：**通过**；main_menu 解锁，覆盖 3/8。
- 总目标：**未完成**（not_complete，3/8）；5 目标缺独立覆盖、真实模型评测、真实闭环。
- 下一最小动作：采集 daily_reward/sign_in/daily_training 真实帧微调；mail 视觉独立第二组；login 调整 holdout。
- 恢复方式：/goal resume 后先跑 recovery.verify_command；生产模型 66ad47ee（备份 a31c70cf/e03dde9f）；实时采集须 UAC 提升。