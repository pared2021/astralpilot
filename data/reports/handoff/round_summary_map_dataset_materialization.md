# objective_028_map_dataset_materialization — duplicate-safe map 数据集物化

【本轮任务】
假设：在不修改原始 `data/dataset` 与 `data/jsonl_finetune_prod` 的前提下，按路径、SHA-256、pHash、CSV split 与预声明 seen-control 生成 train/val/control 三根，就能消除跨 split 别名并把 control 固定为验证专用；最小功能是 `scripts/materialize_map_training_dataset.py --dry-run` 与 final2 三根 dry-run；材料为原始 CSV/图像、objective_025 冻结 split、生产 model/OOD 与现有信任链。成功判据是聚焦回归、Ruff、真实物化、真实 dry-run、全量回归和独立复审均通过；失败判据是源树变化、val/control 进入 train、holdout/seen-control 泄漏、路径逃逸、junction 绕过或输出覆盖被接受；独立验证由未参与实现的 Agent 执行。

【步骤1：编码实现】
- 技术选型：复用既有账本/split 信任链、OpenCV/pHash、排他 JSON 输出与临时目录 rename 发布，不新增依赖。
- 最小基线：先验证冻结 split 与生产工件，再枚举两个源根；同一 SHA 跨 train/val 时保留 val、移除全部 train 别名，同 split 同标签别名排除并记账，异标签冲突失败；holdout 路径/SHA/pHash 与 seen-control 精确/pHash 近重复均不得进入 train/val。
- 路径边界：CSV filename 拒绝绝对路径与 `..`，解析后强制位于声明源根；`_resolve` 在 `Path.resolve()` 前逐组件检查 reparse point，防止 junction/symlink 规范化绕过。
- control 契约：派生 `control/labels.csv` 显式写 `split=control`；dry-run 只把预声明 seen-control 放入 `excluded_seen_control`，control 与 train/val 的 SHA 重叠或非预声明 control 均失败。
- 完整可运行代码：`scripts/materialize_map_training_dataset.py`、`scripts/finetune_map_holdout.py`、`scripts/evaluate_new_model_probe.py` 及对应三个测试文件；核心 final2 已独立复审，最终代码与交接更新冻结在 `data/reports/objective_rounds/objective_028_map_dataset_materialization/snapshot_final4/`。
- 依赖及安装命令：不新增依赖；`pip install -e .`。
- 复现命令：
```bash
pip install -e .
python -m pytest -p no:cacheprovider --basetemp "C:/Users/Administrator/AppData/Local/Temp/objective028_repro" tests/test_finetune_map_holdout.py tests/test_materialize_map_training_dataset.py tests/test_evaluate_new_model_probe.py
python -m ruff check --no-cache scripts/materialize_map_training_dataset.py scripts/finetune_map_holdout.py scripts/evaluate_new_model_probe.py tests/test_materialize_map_training_dataset.py tests/test_finetune_map_holdout.py tests/test_evaluate_new_model_probe.py
python scripts/materialize_map_training_dataset.py --root "D:/xiix" --source-root data/dataset --replay-root data/jsonl_finetune_prod --split-manifest data/reports/objective_rounds/objective_025_map_blind_baseline/split_manifest.json --round-id objective_025_map_blind_baseline --out-root data/reports/objective_rounds/objective_028_map_dataset_final2 --dry-run
python scripts/finetune_map_holdout.py --root "D:/xiix" --data-root data/reports/objective_rounds/objective_028_map_dataset_final2/train --data-root data/reports/objective_rounds/objective_028_map_dataset_final2/val --data-root data/reports/objective_rounds/objective_028_map_dataset_final2/control --out-plan data/reports/objective_rounds/objective_028_map_dataset_materialization/final2_train_plan.json --dry-run
```
- 预期：final2 输出 2186 source / 1881 train / 199 val / 2 control，跨 split 别名归零；dry-run 输出 1881 train、199 val excluded、2 control excluded、holdout 无泄漏。
- 外部成功判据：独立 Agent 复算源树/三根哈希、逐帧 SHA/pHash、split 交集、路径逃逸与 junction 负对照，并确认 finding=0。
- 外部失败判据：任一坏输入被接受、源树变化、control 混入 train、独立复审未通过或真实 dry-run 非零退出。

【步骤2：运行验证】
- 聚焦回归：55 项通过，退出码 0；首次运行有两处旧断言仍期待“路径越界”，修复后的 `_resolve` 更早返回“上级组件”，属于预期错误信息变化。原始失败日志保留为 `focused_tests_final2_initial.log`，修正后 `focused_tests_final2_retry.log` 通过。
- Ruff：6 个物化/dry-run/探针文件 `All checks passed!`，退出码 0。
- 真实物化：`materialize_final2.log`，退出码 0，实测 88.024 秒；source_records=2186、train=1881、val=199、control=2、removed_train_aliases=1、removed_duplicate_aliases=103、holdout_excluded=0、seen_control_near_duplicate_excluded=0、cross_split_aliases_after=0、source_unchanged=true。
- 源树哈希（以下均为 SHA-256）：`data/dataset` 前后均为 `b5f71db70d94b3338b0c794efd325b66f75d1412a44b9251a6c93dfd2c7ea50d`（2162 文件）；`data/jsonl_finetune_prod` 前后均为 `90f8f38b5b680300a926f8d25163e7cf72690c93bd1f7cc099e772a58d7124b3`（28 文件）。
- final2 三根：train labels `5c155171f3e59bfafa8513e0d131dd0807f05fc08eed50e068a5a9e92c2d9b4f`、manifest `7a3e65dc8a95515995412a8760e97bddd91c558c1f1cea5eee943a3eefb55a47`；val labels `ef2e704881d93779291ddf8dd22a28c6d54493b8865187d1a46aa0a5b93d1045`、manifest `6b2b5f7da1903da015f389b7d22174c1e0c2c8eefb5dbe0ff43bb104f4482771`；control labels `da7fd443feffa98d7db5929d7cd4f1522693410686dbbd4f56fdea13a999b28d`、manifest `d71c3a530402259cf54f08f0fd56df2e787f3f9075404b08fd183bd940afc90b`。
- 真实 dry-run：`dry_run_final2.log`，退出码 0，实测 64.204 秒；2082 enumerated / 1881 train / 199 val excluded / 2 control excluded / 0 duplicate / holdout 1 / holdout_leakage=false。
- 全量回归：1649 项收集，1642 passed / 7 skipped，退出码 0，实测 252.994 秒；原始日志 `full_regression_final2.log`，收集日志 `full_regression_final2_collection.log`。
- 交接更新：24 项 handoff 测试通过，Ruff 通过；下一动作改为 `capture_missing_real_targets_read_only`。预览构建成功；预览校验因自定义摘要路径未绑定官方 `HANDOFF.md` 而退出 1，正式交接重建后复验。
- 环境：Python 3.12.10、Torch 2.11.0+cu126、CUDA 12.6、RTX 3060 Ti、OpenCV 4.14.0、NumPy 2.4.6；完整记录 `environment_final2.log`。
- 轮次账本草稿审计：28 轮，24 passed / 4 partial / 0 failed；objective_028 无 errors/gaps，历史 legacy 缺口保持不变。
- 独立验证：final2 独立 Agent 复审 approved，Finding 0；F1/F2/F3 全部关闭，55 项测试、Ruff、2082 张图像 SHA/pHash/尺寸复核与 13/13 对抗检查通过。报告 `independent_review_final2_retry/independent_review.md`，JSON SHA-256 `a8aae96ea028e69ba4a5b0a4ddd3287213ad220b8b54fecae4a228dbf77bf420`。

【步骤3：结果自评】
- 功能跑通：物化器已生成 final2 三根，dry-run 正确排除 val/control 并保持 holdout 无泄漏。
- 稳定性：源树前后哈希一致，输出排他发布，聚焦与全量回归通过；路径边界和 control 契约已有回归覆盖。
- 可复用性：后续训练输入构建可复用 final2 三根、逐帧 manifest 与 split-bound dry-run。
- 错误闭环：CSV filename 逃逸、junction 规范化绕过、control split 误标三处根因已修复；测试断言变化与预览校验路径问题已定位。
- 评分：9.0/10。物化、路径边界、control 契约、真实 dry-run 与独立复审均通过；真实训练、模型泛化、GUI 与真实任务闭环不在本轮证据范围。
- 证据支持：duplicate-safe 数据集物化、源树保留、三根隔离与 dry-run 门禁。证据不支持：候选训练有效、真实模型评测通过、真实任务闭环或总目标完成。

【步骤4：修正迭代】
- F1 根因：CSV filename 只做项目根 containment，未限制声明源根；修复为拒绝绝对路径/`..` 并强制解析后位于源根，补逃逸负对照。
- F2 根因：`_resolve` 先规范化 junction，再检查 reparse，导致检查看到目标路径；修复为 resolve 前逐组件 lstat/reparse 检查，补 junction 回归。
- F3 根因：control 根复用 train split 标记；修复为显式 `split=control`，dry-run 增加 control 专用排除与重叠拒绝。
- 回归修正：两处旧断言只接受“路径越界”，更新为接受更早的“上级组件”；handoff 可移植性测试不再强制不存在于采集 CLI 的 `--root` 参数。
- 二次验证：聚焦 55 项、Ruff、真实物化、真实 dry-run、全量回归、24 项 handoff 测试与 final2 独立复审全部通过；finding=0，允许进入下一阶段，但不等于允许直接运行旧训练脚本。

【本轮最终结果】
- 本轮功能：通过独立验收；final2 三根与 dry-run 门禁可进入下一阶段。
- 总目标：not_complete；真实独立语料仍为 5/8，缺少 login、daily_training、sign_in；真实模型评测与真实任务闭环仍未完成。
- 保留/回退：保留修复前 `objective_028_map_dataset`、首轮复审、全部失败日志与旧快照；不得删除或覆盖。final2 是唯一可进入下一阶段的派生根。
- 下一轮最小目标：用户亲自把游戏窗口置前并进入 login、daily_training、sign_in 之一，系统再执行只读采集；当前两次采集已证明桌面帧被正确拒绝，详见 objective_029。
- 恢复：`/goal resume` 后按 handoff 的 `next_minimal_action.id` 执行；不得重做 objective_028 物化或使用修复前数据训练。
