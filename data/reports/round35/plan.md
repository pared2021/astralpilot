# round35 方案（G38 已知判定同口径 + G39 人工复核口径落地）

> 轮次编号说明：本目录属**目标提示词**轮次序列（round01..round34 之后），
> 与 objective_rounds 账本里的 objective_035_resume_audit 是两套编号，不冲突。

## 1. 界面草图（第一屏不改动）

本轮**不改 GUI 布局**。第一屏仍然是：左侧四类任务入口（每日/主线/宝箱/锄大地）、
右侧当前状态与最近一次识别截图、底部三个按钮（开始 dry-run / 授权执行 / 急停）。
本轮只改「当前状态」里那一行的**语义正确性**：不再出现「已知界面 phone_menu，置信 0.34」
这种自相矛盾的显示；改为「基础界面 unknown（需要人工确认）」+「当前界面 confirm_dialog」。

## 2. 模块清单

| 模块 | 文件 | 动作 |
|---|---|---|
| 融合层 | `astralpilot/cognition/state.py` | 新增 `FusionConfig.min_known_confidence`；把「已知」闸门从**原始加权总分**移到**最终置信**（含区分度调整后的值） |
| 配置 | `astralpilot/core/config.py` | 新增 `perception.fusion.min_known_confidence` 默认值 |
| 装配 | `astralpilot/runtime/bootstrap.py`、`astralpilot/gui/workers.py` | 把配置项接进 `FusionConfig`（引擎与 GUI 同一口径） |
| GUI 诊断闸门 | `astralpilot/gui/pages/tasks.py` | 识别检查改读 `min_known_confidence`（原来读 `unknown_threshold`，与融合层不同口径） |
| 守卫测试 | `tests/test_confidence_known_gate.py`（新增） | 用**真实帧 + 真实 screens.yaml** 钉死：弱证据不判已知、强证据不被误拒 |
| 复核口径 | `scripts/score_reviewed_labels.py`（新增）、`data/reports/round35/reviewed_labels_206.json`（新增） | 206 帧人工复核逐帧真值 + 双口径计分 |
| 冻结提案 | `data/reports/round13/freeze_proposal_v2.json` | 补人工复核口径数字与限定（待用户冻结，本轮不替用户决定） |

## 3. 依赖清单

**不新增任何运行时依赖**（Python 标准库 + 仓库内既有依赖）。
本轮无新的重型设施（无 MLflow/DVC/CVAT/Label Studio）。

## 4. 根因（已实测，非推断）

1. `_finalize` 情况 3 的闸门作用在 **best.total**（三路原始加权总分）上：
   `best.total < unknown_threshold(0.45) -> 拒识`。
2. 情况 4 对外报告的 **confidence** 是扣掉区分度之后的值：
   `conf = 0.72 * total + 0.28 * margin`；两个候选打平时 margin=0，conf 塌到 0.72*total。
3. 于是出现**闸门与报告不同口径**：best.total=0.4661 过闸，但 conf=0.3356 < 0.45，
   融合层照样返回 `known=true`。实测帧：`m2_01_confirm.png`（删除邮件二次确认框，背景被游戏模糊）
   -> `phone_menu, known=true, confidence=0.3356`。
4. GUI 侧「识别检查」闸门（`gui/pages/tasks.py`）本来就要求 `confidence >= 阈值`，
   **两层口径不一致**：GUI 判不通过，融合层却宣称已知。
5. 危险面：融合层的 `known=true` 会让引擎把这张「0.34 置信」的猜测当成已知界面继续规划动作。

## 5. 本轮唯一功能（最小可验证）

**G38**：宣称「已知」必须与对外报告的置信同口径 ——
最终置信低于 `min_known_confidence`（默认 0.45，与 unknown_threshold 同值）且无强证据时，
返回 `screen_id=unknown, known=false`，理由写明「候选打平/证据弱」。

**G39（配套，产出证据不产功能）**：把 206 帧的 7 帧分歧逐帧目视复核，
落成机器可读的人工复核真值文件 + 双口径计分脚本，
让**阈值冻结口径**（用户待决项）有逐帧可核的依据。

## 6. 验收清单

- [ ] A1 真实帧 `m2_01_confirm.png`：修复后底层界面 unknown、known=false、primary=confirm_dialog
- [ ] A2 弱标签口径 206 帧：screen_match **仍 199/206**（不得因本轮改动掉分）
- [ ] A3 已知帧的置信分布：修复后不存在 `known=true 且 confidence < 0.45` 的帧
- [ ] A4 快路径 206 帧：0 帧受影响（本轮前实测 known&conf<0.45 的帧数为 0）
- [ ] A5 负对照：高置信真实帧（assign / travel_stories / guide_page 语义组）**仍判已知**，不得被误拒
- [ ] A6 合成四类任务链 4/4，unmet=0
- [ ] A7 全量回归 0 失败 / 退出码 0
- [ ] A8 双口径计分脚本可复跑，人工复核口径数字可复现
- [ ] A9 轮次账本审计与账本证据绑定硬检查无新增失败
- [ ] A10 完成审计不因本轮改动退化

## 7. 安全边界

只读 + 改识别判定：未连游戏、未发送任何键鼠输入、未改评测集标签（人工复核真值是**叠加层**，
不改动 `manifest_weak_186.json`）、未放宽任何授权门禁。
改动方向是「弱证据更保守」，不增加任何动作。
