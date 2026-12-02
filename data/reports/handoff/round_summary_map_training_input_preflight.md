# objective_030_map_training_input_preflight — final2 冻结 split 消费预检

【本轮任务】
假设：现有 `UiDataset(use_export_split=True)` 能否严格消费 final2 的 train/val/control，必须用路径集合、模型标签覆盖和 control 泄漏探针独立验证；最小功能是 `scripts/validate_map_training_input.py --dry-run`；材料为 final2 三根、生产模型 labels 与既有 manifest。成功判据是预检对干净 fixture 通过、对真实标签缺口 fail-closed、路径逃逸/junction/缺图/control 伪造均被拒绝，并通过独立复审；失败判据是静默丢帧、control 进入 train、坏路径被接受或输出被覆盖。

【步骤1：编码实现】
- 技术选型：复用 `UiDataset` 与既有 `_resolve`/reparse/排他 JSON 输出，不新增依赖。
- 最小基线：逐 split 读取 CSV，强制 split 列、filename 边界、常规文件与模型标签覆盖；用 `UiDataset` 实际 items 与 CSV 路径集合双向比较。
- control 契约：train+control 与 val+control 分别消费，control 路径不得进入 train/val；三根路径两两交集拒绝。
- 完整可运行代码：`scripts/validate_map_training_input.py` 与 `tests/test_validate_map_training_input.py`，冻结在 `data/reports/objective_rounds/objective_030_map_training_input_preflight/snapshot_final2/`。
- 依赖及安装命令：不新增依赖；`pip install -e .`。
- 复现命令：
```bash
pip install -e .
python -m pytest -p no:cacheprovider --basetemp "C:/Users/Administrator/AppData/Local/Temp/objective030_repro" tests/test_validate_map_training_input.py
python -m ruff check --no-cache scripts/validate_map_training_input.py tests/test_validate_map_training_input.py
python scripts/validate_map_training_input.py --root "D:/xiix" --dataset-root data/reports/objective_rounds/objective_028_map_dataset_final2 --model assets/models/uinet.pt --out-report data/reports/objective_rounds/objective_030_map_training_input_preflight/preflight_real_fix.json --dry-run
```
- 预期：干净 fixture 退出 0；真实 final2 因 loading/login/story_complete 标签缺口退出 2，但发布完整 JSON 丢弃清单。
- 外部成功判据：独立 Agent 确认 implementation_approved=true、data_status=failed_expected_model_label_coverage，F1/F2 关闭。
- 外部失败判据：预检把逃逸/junction/缺图/未知标签/control 伪造判为 passed，或真实数据缺口未被记录。

【步骤2：运行验证】
- 聚焦回归：9 项通过，Ruff `All checks passed!`；首次导入错误与缺图异常均已定位并重跑。
- 真实预检：退出码 2，实测 5.137 秒；train 1881 CSV / 1722 UiDataset / 159 missing，val 199 / 114 / 85，control 2 / 2 / 0。
- 标签缺口：train 为 `loading`、`login` 共 159 行；val 为 `story_complete` 共 85 行；control 无缺口。
- control：train/val 泄漏列表均为空，三根路径交集为空。
- 独立验证：implementation_approved=true，data_status=failed_expected_model_label_coverage，Finding 0；9 项测试、Ruff、10/10 负对照通过。[复审 JSON](file:///D:/xiix/data/reports/objective_rounds/objective_030_map_training_input_preflight/independent_review_final2/independent_review.json) SHA-256 `2680558ed942631b2686b6fd4e091670be625c6b28f4e1f17ddd63bc903e9d55`。
- 真实报告：[preflight_real_fix.json](file:///D:/xiix/data/reports/objective_rounds/objective_030_map_training_input_preflight/preflight_real_fix.json)；原始日志 `preflight_real_fix.log`。
- 安全：未训练、未部署、未连接游戏、未创建输入控制器、未发送键鼠输入。

【步骤3：结果自评】
- 功能跑通：预检能消费冻结 split，并准确暴露静默丢帧。
- 稳定性：路径逃逸、junction、缺图、control 伪造与输出覆盖均 fail-closed。
- 可复用性：后续标签扩展或显式排除政策都可复用同一预检。
- 错误闭环：F1/F2 路径边界 finding 已关闭；首次导入与缺图异常已修复。
- 评分：9.0/10。预检实现通过独立验收；真实数据仍不可训练。
- 证据支持：final2 在当前 21 类模型下会静默丢弃 244 帧，必须先解决标签政策。证据不支持：训练收敛、模型泛化、GUI、真实任务闭环或总目标完成。

【步骤4：修正迭代】
- 首次未通过：`_reject_reparse_chain` 导入来源错误；改为从 `finetune_map_holdout` 导入。
- 第二次未通过：缺图在 reparse 检查阶段抛 `FileNotFoundError`；改为缺图进入路径集合不一致报告，存在非常规文件仍拒绝。
- 独立复审 F1/F2 根因：filename 逃逸与 split 内 reparse 未拒绝；修复为 resolve 前逐组件检查、拒绝绝对/`..`、强制 split 根 containment，并补回归。
- 二次验证：9 项测试、Ruff、真实预检与独立复审全部通过；真实数据失败为预期标签覆盖阻断。

【本轮最终结果】
- 本轮功能：预检实现通过独立验收；真实 final2 数据未通过训练消费门禁。
- 总目标：not_complete；不得启动训练。
- 保留/回退：保留首轮复审、初始失败日志、修复前报告与 final2 快照；不删除失败证据。
- 下一轮最小目标：审计 `loading`、`login`、`story_complete` 的语义、样本数与独立组，冻结标签扩展/显式排除政策；在政策确认前不训练。
- 恢复：`/goal resume` 后先读取本报告与 `preflight_real_fix.json`，不要重复实现预检。
