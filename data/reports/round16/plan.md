# round16 方案（G12）：从真实帧的界面标题文字自动裁出真实锚点

## 1. 现状账本（observed）

- mail / daily_training / daily_reward 三个界面**零真实锚点** → 无 OCR 快路径下 0/2、0/3、0/2（round15 实测）。
- round15 判别力表显示：真实模板里**只有标题类元素**能给出干净的窗口（map 标题 0.8121~0.8286 / 负样本 0.3894）。
- 本轮探查：OCR 能在这三个界面的真实帧上稳定定位标题文字像素区域——
  mail「邮箱」[101,39,45,26]、daily_training「每日实训」[101,63,103,34]、daily_reward「获得物品」[909,159,101,31]。
  用这些区域做模板的判别力（运行时 ROI 口径，288 张真实语料）：
  **自有帧 0.9993~1.0；其它界面最高 0.358**；语料里剩下的高分帧经目视/命名核对都是同一画面的其它副本。

## 2. 本轮假设

界面标题文字是天然排他锚点；把它从真实帧自动裁出来并登记，就能补齐零锚点界面，
让无 OCR 快路径（产品 200ms 预算对应的路径）也能认出它们。

## 3. 本轮唯一功能

**新增可复用工具 `scripts/cut_real_title_anchor.py`（从真实帧按标题文字自动裁锚点并登记）**，
并用它给 mail / daily_training / daily_reward 补上 3 个真实锚点 + 接线到界面图。

## 4. 本轮不做

- 不改融合口径、不改门禁；不连游戏、不发真实输入、不推 GitHub；
- 不使用任何含账号信息的像素（UID 文本明确排除）；
- 不追求"一次补齐 25 个界面"——本轮只证明方法可用并补齐手头有帧的三个界面。

## 5. 模块清单

| 模块 | 改动 |
|---|---|
| `scripts/cut_real_title_anchor.py`（新增） | 按标题文字在真实帧里定位→裁剪→登记（index + thresholds） |
| `assets/templates/real/{mail,daily_training,daily_reward}/` | 3 个真实标题锚点（本地素材，按 .gitignore 不入库） |
| `scripts/build_screen_graph.py` | REAL_ANCHORS 增加三个界面；mail 的必需锚点组自动补真实锚点（3b 步） |
| `assets/screens/screens.yaml` | login/map 之外再补三个界面的真实锚点（最小增量） |
| `tests/test_real_title_anchors.py`（新增） | 登记齐全 / 界面图接线 / held-out 帧命中 / 负对照不命中 |

## 6. 依赖清单

新增运行时依赖 **0 个**（opencv / numpy / yaml / 既有 OCR 引擎）。

## 7. 验收清单

1. 三个真实锚点登记齐全（索引 + 阈值 + 界面图接线）；
2. 无 OCR 快路径：29 张真实帧识别率提升（目标 22/29 → 27/29）；
3. OCR 路径不退化（v2 干净集 top-1 ≥ 0.875，污染集对照不退化）；
4. 负对照：三个标题模板在其它界面上不得命中（阈值 0.9 之下最高 0.358）；
5. 合成四类任务链仍 4/4；全量回归退出码 0。

## 8. 判据来源

- 标题定位：`data/reports/round16/_probe_title_ocr.json`（OCR 逐帧命中与像素矩形）；
- 判别力：`data/reports/round16/_probe_title_templates.json`（288 张真实语料，运行时 ROI 口径）；
- 快路径基线：round15 `data/reports/round15/_probe_no_ocr_matrix.json`；
- 铁律 5.4：所有结论挂命令、路径、实测数字。