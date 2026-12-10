# round05 方案（Plan 闸门记录）

## 方向来源

round04 收尾时给出的候选里，**G OOD 拒识修复**被明确标注为"不依赖用户材料"的那条：
round04 的基线显示 NN 层开集拒识 **0%**（12 帧未见界面全被接受为 known），
而目标提示词 §1 把"未知场景必须判 unknown、拒识 ≥ 99%"写成了硬要求。
F（真实模板采集）需要用户开着游戏配合，E（授权执行端到端）需要当轮授权，
所以本轮做 G。

## 一句话登记

- 假设：NN 自己学出来的 `unknown` 类是一个**已经在用但没接到拒识上的信号**；
  接上它就能在不动模型、不用新材料的前提下把拒识率从 0% 拉起来。
- 最小功能：把"NN top-1 = unknown ⇒ known=False"接进推理层（可配置、可关），
  并在冻结集上量出前后差异。
- 原始材料：`assets/models/uinet.onnx|pt`、`assets/models/uinet_ood.npz`、
  `astralpilot/perception/uinet/infer.py`、`astralpilot/runtime/bootstrap.py`、
  `astralpilot/core/config.py`、round04 冻结集（`manifest_clean.json` 与 `eval_clean.json`）。
- 成功判据：
  1. 根因可验证：说清"为什么拒识是 0%"，而不是猜；
  2. 修复后开集拒识率显著上升，且**支持集接受率不下降**（零代价是硬要求）；
  3. 规则可配置、可关闭、有回归测试；
  4. 冻结集上 top-1 与融合层行为**不退化**。
- 失败判据：靠调阈值硬压（实测阈值扫描显示特征空间里没有可分性）；
  支持集接受率下降；合成端到端回归被搞坏。
- 独立验证机制：改前/改后**同一冻结集**对照（`ood_fix_comparison.json`）；
  单元测试 + 真实标题屏帧的集成检查；全量回归。

## 模块清单

| 模块 | 职责 | 新增/改动 |
|---|---|---|
| `astralpilot/perception/uinet/infer.py` | top-1 是拒识类时强制 known=False，记录 `rejected_by` | 改动 |
| `astralpilot/runtime/bootstrap.py` | 把配置项接到 InferConfig | 改动 |
| `astralpilot/core/config.py` | 新增 `reject_on_unknown_class` / `unknown_class` 默认值 | 改动 |
| `tests/test_unknown_class_rejection.py` | 拒识规则单元 + 真实帧集成回归（4 条） | 新增 |
| `data/reports/round04/_ood_threshold_sweep.py` | 阈值扫描（证明"调阈值"这条路走不通） | 新增（round04 目录） |
| `data/reports/round04/_compare_before_after_ood.py` | 改前/改后指标对照 | 新增（round04 目录） |

## 依赖清单

**不新增任何运行时依赖**。

## 本轮验收清单

1. `python -m pytest tests/test_unknown_class_rejection.py -q` → 4 passed；
2. `python scripts/evaluate_real_samples.py --manifest data/reports/round04/manifest_clean.json --out data/reports/round04/eval_clean_after_ood.json`
   → NN 开集拒识 11/12；
3. `python data/reports/round04/_compare_before_after_ood.py` → 前后对照；
4. `python -m pytest -q` → 退出码 0（合成端到端不能被这条规则搞坏）。

## 十倍目标（只写不执行）

把"拒识"从**一个分数**变成**一组互补证据**：分类器自己的拒识类（unknown）、
OOD 开集距离、模板/OCR 的证据缺失，三者任一成立就拒识，并且每次拒识都留下
"是哪一路拒的"的原因（`rejected_by`）。这样拒识率不再是调参调出来的，
而是可以按界面类型分别验证的。

## 本轮明确不做

- 不重训模型、不改 OOD 库（真实帧进库需要用户材料 → 属 F）。
- 不动合成环境的界面图与任务逻辑。
- 不推 GitHub。
