# round29 方案（G26）：用稳定 UI 元素给缺锚点的界面补真实锚点（先量判别力，再决定接不接）

## 1. 现状（observed）

- 无 OCR 快路径在 206 帧弱标注集上认不出的界面：**dialog 0/26、esc_menu 0/15**（其它界面 22/30 travel_stories、1/1 login 等）。
- 这两个界面**没有任何真实锚点**：dialog 只有"Enter"提示可用（26 帧位置漂移 0），esc_menu 只有"设置"标题（15 帧漂移 3）。
- round15 的判别力表口径：**运行时 ROI 口径**（登记 rect 附近 search_pad=30 内匹配）。

## 2. 本轮唯一功能

**给缺锚点的界面从真实帧裁候选锚点，先在全域 288 帧语料上量判别力，只有窗口够宽才接进界面图。**

## 3. 本轮假设

界面标题/提示是天然排他锚点，但**必须实测**：有些元素（如"Enter"）在大世界弹对话时也出现，
接进去反而会把世界帧判成对话 —— 所以要先量窗口宽度再决定。

## 4. 本轮不做

- 不接判别力不够的候选（明确记录被否掉的那一个）；
- 不改门禁/授权口径；不连游戏、不发真实输入、不推 GitHub。

## 5. 模块清单

| 模块 | 改动 |
|---|---|
| `data/reports/round29/_probe_candidate_anchors.py`（新增） | 候选锚点裁剪 + 全域 ROI 判别力实测（含窗口宽度判据） |
| `assets/templates/real/esc_menu/title_real_*.png` + index.yaml | esc_menu 的真实标题锚点（本地素材，按 .gitignore 不入库） |
| `assets/screens/screens.yaml` + `scripts/build_screen_graph.py` | esc_menu 节点挂上真实锚点 |
| `tests/test_real_esc_menu_anchor.py`（新增 3 条） | 登记/接线 + 窗口够宽 + 被否掉的候选留证据 |
| `data/reports/round29/` | 方案、报告、状态、证据哈希 |

## 6. 依赖清单

新增运行时依赖 **0 个**。

## 7. 验收清单

1. esc_menu 锚点登记 + 接线，且判别力窗口 >= 0.05；
2. dialog 的"Enter"候选**被否掉**且有证据（窗口 < 0.05）；
3. 无 OCR 快路径 206 帧：esc_menu 0/15 → 15/15，总数 148 → 163；
4. OCR 路径不退化；合成四类任务链仍 4/4；全量回归退出码 0。

## 8. 判据来源

- 候选与语料：round17 的弱标注集与 OCR 结果；
- 判别力口径：round15 的运行时 ROI 表；
- 铁律 5.4：结论挂命令、路径、实测数字。