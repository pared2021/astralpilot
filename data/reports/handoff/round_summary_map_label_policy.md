# objective_031_map_label_policy — map 缺口标签政策审计

【本轮任务】
假设：final2 中 `loading`、`login`、`story_complete` 的语义、数量、来源与近重复独立组可以在不应用任何标签政策的前提下被准确审计；最小功能是 `scripts/audit_map_label_policy.py --dry-run`；材料为 final2 冻结三根、objective_030 真实预检、21 类生产模型与既有清单。成功判据是计数与预检一致、259 个帧引用可复算、非法计数类型被拒绝、政策始终待用户确认且独立复审 Finding 0；失败判据是自动映射/排除、静默丢帧、坏类型被接受、输出被覆盖或无法独立复算。

【步骤1：编码实现】
- 技术选型：复用 OpenCV/pHash、CSV 读取、模型标签读取与排他 JSON 输出；不新增依赖，不训练、不部署、不发送输入。
- 最小基线：逐 split 读取 CSV，比较 outside 标签行数与 preflight；对缺口帧计算 SHA-256 与 DCT pHash，以阈值 5 做并集独立组统计，并给出 `add_class`/`map_to` 候选及风险。
- 完整可运行代码：`scripts/audit_map_label_policy.py` 与 `tests/test_audit_map_label_policy.py`，修复版冻结于 `data/reports/objective_rounds/objective_031_map_label_policy/snapshot_final_fix1/`；冻结清单 SHA-256 为 `8b6a3ae59f4b0357479cece9b84c7734d527c88d737b36e67884cd9cf9770e50`。
- 关键修复：`_preflight_outside_count` 仅接受 list 或 `type(value) is int and value >= 0`，显式排除 `bool`、`float`、字符串、`None` 与负数；错误仍发布可解析 JSON，并返回 `audit_status=failed`。
- 依赖及安装命令：不新增依赖；既有环境执行 `pip install -e .`。
- 复现命令：
```bash
pip install -e .
python -m pytest -p no:cacheprovider tests/test_audit_map_label_policy.py
python -m ruff check --no-cache scripts/audit_map_label_policy.py tests/test_audit_map_label_policy.py
python scripts/audit_map_label_policy.py --root "D:/xiix" --dataset-root data/reports/objective_rounds/objective_028_map_dataset_final2 --model assets/models/uinet.pt --preflight-report data/reports/objective_rounds/objective_030_map_training_input_preflight/preflight_real_fix.json --out-policy data/reports/objective_rounds/objective_031_map_label_policy/label_policy_audit_final.json --dry-run
```
- 预期：`audit_status=passed`，`policy_status=pending_user_confirmation`，`policy_applied=false`，`user_confirmation_required=true`；三个标签计数与独立组可复现。
- 外部成功判据：独立 Agent 复算 `comparison.all_match=true`、5/5 非法类型拒绝、2/2 合法 int/list 正对照通过、CLI fail-closed，且 `approved=true`、Finding 0。
- 外部失败判据：任何计数/哈希/独立组不一致，`true` 或 `1.0` 被接受，政策被自动应用，或独立复审不批准。

【步骤2：运行验证】
- 实测/observed：修复版 focused pytest 原始日志为 `........... [100%]` / `11 passed in 2.25s`；Ruff 为 `All checks passed!`。独立复跑为 `11 passed in 1.94s`，wall 2.957136 秒；Ruff wall 0.128136 秒。
- observed：真实审计退出码 0；`loading` 82 帧/26 pHash 独立组，`login` 77 帧/2 组，`story_complete` 85 帧/21 组；`errors=[]`。原始日志保留 Torch `pynvml` deprecation FutureWarning。
- derived：259 个缺口帧均唯一 SHA；259 个报告帧引用 missing=0、SHA mismatch=0。模型 SHA-256 为 `66ad47ee486975e232ffef1ab4a6ececeebdb72627f0dd8645158959f95db15b`；preflight SHA-256 为 `a0f0c57429a12b9b43628ea0eae3a1801e35c424b37363c6d59719269a52a89d`。
- observed：修复前后真实统计字段差异为 0；旧快照 `true`/`1.0` 绕过被实际复现，当前实现均返回 `audit_status=failed`；正确 `int=1` 与 `list=[{}]` 返回 passed。
- 独立验证：未参与实现的独立 Agent 生成 `independent_review_fix1`，结论 `approved=true`、Finding 0；`review_validation.json` 的 37 项产物/哈希检查全部通过。独立复审 JSON SHA-256 为 `264bfefa5750e966bbb9ff915260e56c6cea5058c5a51cd82312437746200e89`。
- 输入：final2 train/val/control CSV SHA-256 分别为 `5c155171f3e59bfafa8513e0d131dd0807f05fc08eed50e068a5a9e92c2d9b4f`、`ef2e704881d93779291ddf8dd22a28c6d54493b8865187d1a46aa0a5b93d1045`、`da7fd443feffa98d7db5929d7cd4f1522693410686dbbd4f56fdea13a999b28d`。
- 输出：`label_policy_audit_final.json` SHA-256 为 `ff7b566de8c7ffc79b775bc8069ff5f150f2be605cc0968401f0210f72478997`；完整原始日志位于 `data/reports/objective_rounds/objective_031_map_label_policy/`。
- 资源消耗：已记录命令 wall time；未采集峰值内存/CPU，标记 unverified，不据此宣称性能达标。
- 安全：`model_trained=false`、`model_deployed=false`、`game_window_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent=false`。

【步骤3：结果自评】
- 功能跑通：真实 final2 标签缺口审计通过独立验收。
- 稳定性：路径逃逸、缺图、输出覆盖、异标签冲突与非法计数类型均保持 fail-closed。
- 可复用性：后续新增类别、显式映射或排除都可复用同一逐帧/独立组审计。
- 错误闭环：首轮导入错误、preflight 列表兼容问题和独立复审 F1 均有原始失败证据、修复和重跑。
- 评分：9.0/10。审计工程通过；候选政策语义、训练与真实泛化尚未验证。
- asserted/unverified：`source=unknown` 的真实游戏来源未独立证明；候选政策产品语义未确认；未验证训练收敛、模型泛化、GUI、真实任务闭环、峰值资源或总目标完成。

【步骤4：修正迭代】
- 首次未通过：`_reject_reparse_chain` 从错误模块导入，测试收集报 `ImportError`；改为从 `scripts.finetune_map_holdout` 导入后重跑。
- 第二次未通过：真实 preflight 的 `rows_with_outside_labels` 是明细列表，审计按整数比较，产生 train/val/control 不一致；改为兼容 list 与整数并保留失败报告，真实统计不变。
- 独立复审 F1：Python 相等比较使 `True == 1`、`1.0 == 1`，实际缺口为 1 时可绕过；根因是缺少精确整数类型契约。修复为 `_preflight_outside_count`，并新增 `True、1.0、"1"、None、-1` 五项回归。
- 二次验证：11 项 focused pytest、Ruff、真实审计、独立负对照和独立复审全部通过；F1 closed，未淘汰方案。

【本轮最终结果】
- 本轮功能：通过独立验收；仅完成“审计与候选政策”，未应用映射或排除。
- 总目标：not_complete；不得据本报告直接训练或宣称真实能力。
- 保留/回退：保留首次导入失败、preflight 列表误判、首轮独立复审与 fix1 全部证据；无失败证据删除。
- 下一轮最小目标：等待用户确认三个标签的 `add_class`/`map_to`/排除语义；确认前不训练。另需先完成新增 GitHub 生命周期要求的首次仓库确认与配置。
- 距离总目标仍缺：`login`、`daily_training`、`sign_in` 真实独立语料，用户确认导入与标签政策，真实模型评测，四类任务与 GUI 真实验证，真实任务闭环或权限阻塞记录，以及授权 GitHub 仓库配置和同步。
- GitHub 同步状态：`not_configured`。`gh` 已登录账号 `pared2021`，但 `D:/xiix` 不是 Git 仓库且无 remote；尚未获得仓库名、可见性、许可证和非代码产物上传授权，因此未创建仓库、未提交、未推送，commit SHA 为空。
