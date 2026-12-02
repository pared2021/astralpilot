# objective_027_map_holdout_finetune — map 盲帧隔离训练计划 dry-run

【本轮任务】
假设：在不调用训练器、不部署、不连接游戏的前提下，复用 objective_025 的账本/split 信任链，枚举真实训练根并按路径、SHA-256、pHash、CSV split 与重复记录生成过滤计划，就能在候选训练前发现并阻止盲帧、控制集和验证集泄漏；最小功能是 `scripts/finetune_map_holdout.py --dry-run`；材料为冻结 split、生产 model/OOD、`data/dataset` 与 `data/jsonl_finetune_prod`。成功判据是 15 项回归、Ruff、真实 dry-run 的拒绝/正对照、独立负对照与复审通过；失败判据是 val 进入 train、跨 split 同 SHA、holdout/seen-control 近重复、重复路径/异标签别名或输出覆盖被接受；独立验证由未参与实现的 Agent 执行。

【步骤1：编码实现】
- 技术选型：复用 `load_trust_context`、账本 artifact 哈希、OpenCV/pHash 与既有排他 JSON 输出，不新增依赖，不修改 `UiDataset` 或 `train()`。
- 最小基线：先验证账本→split→holdout 来源链与生产 model/OOD 哈希，再枚举 `labels.csv` 的逐帧路径、SHA、pHash、标签和 split。
- 过滤策略：CSV 只允许 `train`/`val`；val 显式排除；train/val 同 SHA fail-closed；同 SHA 同标签 train 别名排除并记账；重复路径或异标签别名失败；holdout 路径/SHA/pHash 泄漏失败；seen-control 精确排除且 pHash 近重复失败；输出不可覆盖、不可越界、拒绝 reparse。
- 完整可运行代码：`scripts/finetune_map_holdout.py` 与 `tests/test_finetune_map_holdout.py`，最终冻结在 `data/reports/objective_rounds/objective_027_map_holdout_finetune/snapshot_final3/`。
- 依赖及安装命令：不新增依赖；`pip install -e .`。
- 复现命令：
```bash
pip install -e .
python -m pytest -p no:cacheprovider --basetemp "C:/Users/Administrator/AppData/Local/Temp/astralpilot_objective_027" -o addopts="--tb=short" tests/test_finetune_map_holdout.py
python -m ruff check --no-cache scripts/finetune_map_holdout.py tests/test_finetune_map_holdout.py scripts/handoff.py tests/test_handoff.py
python scripts/finetune_map_holdout.py --root "D:/xiix" --split-manifest "data/reports/objective_rounds/objective_025_map_blind_baseline/split_manifest.json" --out-plan "data/reports/objective_rounds/objective_027_map_holdout_finetune/train_plan_after_review_fix.json" --dry-run
```
- 预期：干净派生数据应退出 0 并输出 `holdout_leakage=false`；当前原始数据因跨 split SHA 别名应退出 2，且不生成计划。
- 外部成功判据：独立复审 finding=0，所有坏输入被拒绝/排除，正对照可生成计划；外部失败判据：任一泄漏进入 train、输出被覆盖或当前数据被错误判为可训练。

【步骤2：运行验证】
- 首次实测：真实 dry-run 在 `login__00005.png` 与 `login__00006.png` 的精确 SHA 别名处退出 2；根因是初始策略把同 SHA 同标签别名视为致命错误。改为从训练计划排除并记录 canonical 后，生成 2186 enumerated / 2080 train / 2 seen-control / 104 duplicate alias / 1 holdout 的中间计划。该中间计划随后被独立复审判定为无效，保留为 `train_plan.json`，不得用于训练。
- 第一次独立复审：High 1 / Medium 1。High 为 198 行 CSV `split=val` 进入 train；Medium 为 seen-control 缺 pHash 近重复门禁。报告 `independent_review.md` SHA-256 `38c24345f88cea190d2d993b7d7b299f81e396c4366705b4fb7d7214adf39290`，JSON `c66c9c91300122c7fa3681ff5a147285a03a34363a1412f9d9cea9e8eb6beeeb`。
- 修正后实测：15 项回归 `15 passed in 2.57s`；真实 dry-run 退出 2，完整错误为：
```text
ValueError: 训练/验证存在跨 split SHA-256 别名：[('data/dataset/images/stamina_farm__00052.png', 'data/dataset/images/stamina_farm__00072.png')]
```
这证明 val/seen-control 门禁已生效，但当前原始数据仍不可直接训练。
- 第二次独立验证：final2 Agent 独立复跑 15/15、Ruff、10/10 负对照与真实 dry-run，确认 F1/F2 关闭、finding=0、旧计划未变且未生成新计划。报告 SHA-256 `965723f1df12ab4181e64d1945744726a47edf6be3be9c37ecb24bfef266a5bf`，JSON `99b22036a85bb08fb10779be795bbfc63fa251cc3e6d2872e4dafb76976edb32`，命令日志 `af9f31ff52769f9d51d9d99840a6776d0c9fdc8d34832307139660b8b3abf31c`。
- 最终回归：15 项 dry-run 测试通过；24 项 handoff 测试通过；4 个改动 Python 文件 Ruff `All checks passed!`。
- SHA-256：final3 manifest `3f930d36660d82d87e67dc42ed1020ce99a50ed63936e39c1ce7f47e6cae2832`；dry-run 脚本 `589fe286f94613f7c7ee82f0df8bec239f8602d117649bfaa42ac88a9c9a0221`；测试 `d754c5e90514462f03ac11972a5341af75f7a61812dd7b4a90287b93e8d48065`；split `1149d38072cdd3185a5c4d45fb1d74223799b64abe64aa08928a0bbfabe79582`；中间无效计划 `071bc58a847412ae4380fb8910beddcb6a1d352c988e6a27caaa283bb5f82da9`；最终拒绝日志 `95a6f6ff106a3391f917101327125c46f23ed8efe1fa274858bd753d74476bfd`。
- 资源/安全：真实 dry-run 约数十秒，CPU 图像解码与哈希；未调用 `train()`、未部署、未连接游戏、未创建输入控制器、未发送键鼠输入。Torch 仅因复用探针模块间接导入，`uinet.train` 未加载。

【步骤3：结果自评】
- 功能跑通：dry-run 能枚举真实根、验证信任链、过滤 val/重复/seen-control、拒绝 holdout 与跨 split 别名，并在干净 fixture 生成计划。
- 稳定性：两轮独立复审后 finding=0；真实数据被 fail-closed 拒绝，未产生可误用的新计划。
- 可复用性：后续派生数据集和候选训练可复用同一逐帧计划与泄漏门禁。
- 错误闭环：精确 SHA 别名策略、val 泄漏、seen-control pHash 缺口、跨 split 别名均已定位、修复并独立复跑。
- 评分：8.0/10。门禁与错误闭环较强；当前真实数据仍被跨 split 别名阻塞，全仓最终审计尚未在本轮发布。
- 证据支持：objective_027 门禁有效，当前原始数据不可直接训练。证据不支持：候选训练有效、模型泛化、真实任务闭环或总目标完成。

【步骤4：修正迭代】
- 首次未通过：同 SHA 同标签别名使真实 dry-run 退出 2；根因是初始策略未区分“重复权重”与“坏数据”。改为同标签别名排除并记账，异标签/路径重复失败。
- 第二次未通过：独立复审 High 1 / Medium 1；根因是忽略 CSV split 且 seen-control 只做精确匹配。修复为先 split 过滤再去重、跨 split SHA fail-closed、seen-control pHash 门禁，并补 4 项回归。
- 第三次未通过：修复后真实 dry-run 退出 2，发现 `stamina_farm__00052.png`（train）与 `stamina_farm__00072.png`（val）同 SHA。这是真实数据隔离缺陷，不是实现回归；按契约拒绝，不降低门禁。
- 二次验证：15/15、Ruff、24 项 handoff 测试与第二次独立复审全部通过；当前仅允许进入 duplicate-safe 派生数据集阶段。

【本轮最终结果】
- 本轮功能：dry-run 门禁通过独立验收；当前原始数据被正确拒绝，尚未生成可训练计划。
- 总目标：not_complete；真实语料 5/8、真实 NN 评测、真实任务闭环和最终完成审计仍未完成。
- 保留/回退：保留初始无效计划、两次复审、全部失败日志与旧快照；不回退门禁。
- 下一轮最小目标：在 `objective_028_map_dataset` 生成 duplicate-safe 派生 train/val，保留 val、移除 train 跨 split 别名，重新运行 dry-run。
- 恢复：`/goal resume` 后按 handoff 的 `materialize_duplicate_safe_map_dataset` 执行；不得使用旧 `train_plan.json` 或直接运行旧训练脚本。
