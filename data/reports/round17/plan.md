# round17 方案（G13）：把评测集从 29 帧扩到 206 帧，并修掉"真实模板录了却没接线"的系统缺陷

## 1. 触发（探查驱动）

- round16 的 top-1 = 1.0 建立在 **29 张**带标签帧上，样本太小、且模板与评测帧同会话 → 偏乐观。
- 仓库里其实有 **281 张**真实窗口截图（live_session 271 / real_frames 33 / 用户导入 18），
  其中 186 张能靠 OCR 关键词自动归类 → **评测集可以扩容**。
- 审计发现：**27 个真实模板里 14 个是"孤儿"**——索引里有、界面图上却从没挂上
  （world / phone_menu / task_menu / battle 的真实锚点全都没接线，travel_stories 甚至没有节点）。
  这正是"快路径认不出真实画面"的根因之一。

## 2. 本轮唯一功能

**让真实素材真正接进识别链：① 弱监督自动标注扩容评测集；② 把孤儿模板全部接线；
③ 强证据门槛按真实模板标定口径下调。**

## 3. 本轮假设

快路径认不出真实画面，不是"素材不够"这么简单，而是**素材没接线** + **强证据门槛按 mock 标定**；
接上线并把门槛对齐真实模板的实测尺度后，无 OCR 快路径的识别率应显著上升。

## 4. 本轮不做

- 不改门禁、不发真实输入、不连游戏、不推 GitHub；
- 不追求"所有界面都认得出"（dialog / esc_menu 没有可用锚点，属素材缺口）；
- 不动 OCR 引擎与预算策略（另开一轮）。

## 5. 模块清单

| 模块 | 改动 |
|---|---|
| `scripts/ocr_corpus_titles.py`（新增） | 全语料逐帧 OCR → 标题候选 + 像素矩形 |
| `scripts/build_weak_labeled_eval_set.py`（新增） | 标题区优先的弱监督标注 → 带标签评测集 |
| `scripts/measure_real_fast_path.py`（已固化） | 无 OCR 快路径实测（支持 --no-ocr / --skip-template-matrix） |
| `astralpilot/cognition/state.py` | 强证据门槛参数化 `strong_template_score`（0.85 → 0.80，按真实模板实测尺度） |
| `assets/screens/screens.yaml` + `scripts/build_screen_graph.py` | 13 个孤儿模板接线 + 新增 travel_stories 节点与边 |
| `assets/templates/_quarantine/` | 3 个未被索引引用的 PNG 移出命名空间（保留数据，不再每帧白匹配） |
| `tests/test_real_template_thresholds.py` 等 | 现有守卫测试继续锁口径 |

## 6. 依赖清单

新增运行时依赖 **0 个**。

## 7. 验收清单

1. 弱监督评测集 ≥ 200 帧、覆盖 ≥ 8 个界面，且抽检标签正确；
2. 孤儿模板数从 14 降到 0（审计脚本可复跑）；
3. 无 OCR 快路径在扩容后的评测集上 top-1 明显高于扩容前（基线 24/186 = 12.9%）；
4. 合成环境四类任务链仍 4/4（强证据门槛改动不得回归 mock）；
5. 全量回归退出码 0。

## 8. 判据来源

- 语料与标题：`data/reports/round17/corpus_titles.json`（281 帧 OCR）；
- 弱标注与分组：`data/reports/round17/corpus_screen_groups.json`；
- 孤儿审计：`data/reports/round17/_orphan_templates.json`；
- 快路径实测：`data/reports/round17/_probe_weak_fast_path.json`；
- 铁律 5.4：结论挂命令、路径、实测数字；弱监督标签必须标注为 derived 并抽检。