# round04 方案（Plan 闸门记录）

## 方向来源

round03 收尾时给出的下一轮候选里，**C 模板/OCR 基线实测**被标为"对总目标最关键"。
本轮直接做 C，不再重新征询方向：目标提示词 §1 明确写了"统计阈值是第一轮基线实测后由用户确认冻结"，
而四个阈值（top-1 ≥ 95%、关键按钮召回 ≥ 99%、拒识 ≥ 99%、单帧 ≤ 200ms）至今**一个实测数字都没有**。
没有基线就既不能冻结阈值，也无从判断该往哪修。

## 一句话登记

- 假设：只要把真实帧按"是否进过训练"切开，并给出可复跑的评测流程，
  就能拿到四个阈值的**诚实基线**，从而知道差距在哪、该先修哪一条。
- 最小功能：冻结测试集构建器 + 干净/污染双分片评测 + 延迟归因 + 阈值冻结建议。
- 原始材料：`data/real_frames/*/manifest.json`（7 个会话 29 帧真实标注帧）、
  `data/real_jsonl/*.jsonl`、`data/jsonl_*/images`（训练语料，图片名即 sha256）、
  `assets/screens/screens.yaml`（界面图锚点）、`scripts/evaluate_real_samples.py`（既有离线评测器）、
  `assets/models/uinet*.onnx|pt|npz`（NN 与 OOD 阈值）。
- 成功判据：
  1. 冻结测试集可复跑构建，且明确标出每帧是否进过训练（含感知近重复检查）；
  2. 四个阈值各有实测数字（干净集为主，污染集作对照）；
  3. 每个未达标项有**可验证的根因**（不是猜测）；
  4. 给出阈值冻结建议（供用户确认）。
- 失败判据：只有污染集数字；把 mock/fixture 当真实语料；用训练帧自证；
  延迟数字来自与产品不同的评测配置而不加说明。
- 独立验证机制：同一评测器跑两个分片（干净/污染）互相对照；产品配置与评测配置两条延迟路径互相对照；
  冻结集清单落盘并带 sha256，可由第三方重跑。

## 界面/产物草图

本轮无 GUI 改动。产物是数据与报告：

```text
data/reports/round04/
  frozen_test_set.json      # 冻结测试集：每帧标签/会话/sha256/是否进过训练/近重复组
  manifest_clean.json       # 干净集清单（17 帧）—— 可直接喂给评测器
  manifest_full.json        # 全量集清单（29 帧）—— 对照组
  eval_clean.json           # 干净集评测原始结果（逐帧）
  eval_full.json            # 全量集评测原始结果
  baseline_metrics.json     # 四个阈值的实测值 + 判定 + 根因
  bootstrap_policy_latency.json  # 产品真实配置下的逐帧延迟与准确率
  freeze_proposal.json      # 阈值冻结建议（待用户确认）
  report.md / round04_state.json / evidence_hashes.json
```

## 模块清单

| 模块 | 职责 | 新增/改动 |
|---|---|---|
| `scripts/build_frozen_real_test_set.py` | 冻结测试集构建：会话划分 + 精确 sha256 + 感知近重复 | 新增 |
| `data/reports/round04/_baseline_analysis.py` | 四阈值实测汇总 + 根因归因 | 新增（报告脚本） |
| `data/reports/round04/_bootstrap_policy_latency.py` | 产品真实配置的逐帧延迟/准确率 | 新增（报告脚本） |
| `data/reports/round04/_inventory_manifests.py` | 清单清点（标签/来源/尺寸/泄漏初筛） | 新增（报告脚本） |
| `data/reports/round04/_summarize_eval.py` | 两分片指标汇总 | 新增（报告脚本） |
| `data/reports/round04/_latency_breakdown.py` | 延迟逐帧归因（模板/OCR/NN） | 新增（报告脚本） |
| `data/reports/round04/_product_policy_latency.py` | 对照：runner 配置（force_ocr_every=1）下的延迟 | 新增（报告脚本） |

## 依赖清单

**不新增任何运行时依赖**。新增脚本只用标准库 + 已有的 numpy/cv2/PyYAML（均为既有依赖）。

## 本轮验收清单

1. `python scripts/build_frozen_real_test_set.py --out data/reports/round04/frozen_test_set.json --clean-manifest ... --full-manifest ...`
   → 打印 total/clean/contaminated 与标签分布。
2. `python scripts/evaluate_real_samples.py --manifest data/reports/round04/manifest_clean.json --out data/reports/round04/eval_clean.json`
   → 干净集逐帧结果 + 汇总。
3. `python data/reports/round04/_baseline_analysis.py` → 四个阈值的实测与判定。
4. `python data/reports/round04/_bootstrap_policy_latency.py` → 产品配置下的延迟与准确率。

## 十倍目标（只写不执行，等用户确认）

把"识别"从**每帧跑一遍全屏 OCR 的重流程**，改成"**先便宜后昂贵、只在必要时才花钱**"的证据流水线：
模板命中与文字锚点先行 → 只有分歧或低置信才升级到 OCR/NN →
每条结论都带证据链（哪张图、哪个锚点、多少分），可回放、可复核、可追责。
届时"界面判断"不再是一个分数，而是**一份带出处的证据包**；阈值也不必靠拍脑袋，
而是按证据强度自动分级（命中锚点=强、只有文字=中、只有模型=弱）。

## 本轮明确不做

- 不训练/不发布模型（NN 与 OOD 阈值保持现状，只做评测与归因）。
- 不采集新的真实帧与真实模板（**需要用户开着游戏配合**，是下一轮的输入项）。
- 不改界面图（screens.yaml）—— 缺真实锚点的事实先记录，不擅自用合成模板顶替。
- 不推 GitHub（推送属外部可见动作，等用户确认）。
