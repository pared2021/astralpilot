# round15 方案（G9）：按实测标定真实模板阈值，让已验证的真实锚点在无 OCR 快路径下真正生效

## 1. 现状账本（observed）

- **无 OCR 产品路径**在 29 张真实帧上的识别结果（`data/reports/round15/_probe_no_ocr_matrix.json`）：
  login 12/12、world 4/4、main_menu 2/2、**map 1/4**、**mail 0/2**（→world）、
  **daily_training 0/3**（→main_menu）、**daily_reward 0/2**（→unknown）。
  认不出的帧全部落在 `known=false`（fail-closed，不假装成功）。
- **根因分两类**：
  ① **素材缺口**（mail / daily_training / daily_reward 没有任何真实锚点）→ 属 F，需用户采集；
  ② **阈值定得太高，真实锚点形同虚设**：`real/map/title_real` 在 4 张真实 map 帧上稳定打 **0.8243~0.8286**，
     但阈值是 **0.9** → 一帧都命不中；`real/world/btn_phone_real` 在 world 帧上打 **0.9155~0.9215**，阈值 0.95 → 也命不中。
- **OCR 兜底不是出路**：实测每帧对 23 个标题 ROI 做 OCR 要 **~20 秒**（每次 OCR 调用约 870ms 固定开销，
  成本由**调用次数**而不是面积决定）→ 多 ROI 兜底直接打穿 200ms 预算；快路径只能靠模板。

## 2. 本轮假设

把真实模板的阈值按**实测**（同屏真实帧最低分 vs 异屏真实帧最高分 + 负对照）重新标定，
就能让已有真实锚点在无 OCR 快路径下生效，真实画面识别率从 19/29 提升到 23/29 左右，且不引入误命中。

## 3. 本轮唯一功能

**真实模板阈值标定 + 负对照**（每个被改的模板都必须给出 own_min / cross_max / 阈值 / 余量四个实测数字）。

## 4. 本轮不做

- 不新增真实模板（素材缺口留给 F；本轮只产出"裁哪个界面、裁哪块"的实测清单）；
- 不改融合口径与门禁；不连游戏、不发真实输入、不推 GitHub。

## 5. 模块清单

| 模块 | 改动 |
|---|---|
| `assets/templates/thresholds.yaml` | 按实测重标定个别真实模板阈值（只降有证据的） |
| `astralpilot/perception/fusion.py` | 可能需要：让被标定后的真实锚点在无 OCR 路径下参与判定（按实测结果决定是否改） |
| `data/reports/round15/` | 三个探针（无 OCR 矩阵 / ROI OCR 成本 / 全域阈值标定）+ 六节报告 + 状态 |
| `tests/test_real_template_thresholds.py` | 新增：阈值必须落在 own_min 与 cross_max 之间（防止以后再定虚高阈值） |

## 6. 依赖清单

新增运行时依赖 **0 个**（opencv / numpy / yaml 既有）。

## 7. 验收清单

1. 每个改阈值的模板有四个实测数字（own_min / cross_max / 阈值 / 余量）；
2. 无 OCR 路径 29 帧识别率提升（目标：map 1/4 → 4/4，world 不再依赖 OCR）；
3. 全域真实语料（约 330 张）上该模板无其它帧越阈（负对照）；
4. 合成环境四类任务链仍 4/4；全量回归退出码 0。

## 8. 判据来源

- 无 OCR 路径实测：`data/reports/round15/_probe_no_ocr_matrix.json`（本轮探针 1）；
- ROI OCR 成本实测：`data/reports/round15/_probe_roi_ocr.json`（本轮探针 2）；
- 全域阈值标定：`data/reports/round15/_probe_template_calibration.json`（本轮探针 3，含负对照）；
- 铁律 5.4：每条结论挂命令、路径、实测数字，分级 observed / derived / asserted。