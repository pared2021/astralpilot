# round11 方案（Plan 闸门记录）

## 方向来源

round10 收尾候选 **G4 采集窗口校验**（不需要用户材料）：round10 取证到"抓错窗口"的帧
确实进过语料目录，本轮把它从"能复现"变成"进不来"。

## 一句话登记

- 假设：错窗帧被识别出来只是事后发现；真正的防线必须在**入库前**，且要有回归测试。
- 最小功能：交叉校验本帧重抓 + 采集入口开启校验 + 入库闸门抽成可测函数 + 真实错窗帧做端到端闸门测试。
- 原始材料：`astralpilot/capture/window.py`、`scripts/capture_real_frame.py`、
  `scripts/capture_real_target.py`、`data/real_captures/20261130_missing_targets_*`。
- 成功判据：本帧必须重抓；采集入口必须开校验；闸门三条件同时成立且可测；
  真实错窗帧必须过不了闸门；全量回归退出码 0。
- 失败判据：只改文档不改代码；闸门只测表达式不测真实帧；改完不复测。
- 独立验证机制：真实错窗帧端到端闸门测试 + 桩化交叉校验单元测试 + 全量回归。
- 本轮明确不做：不采集真实素材；不改阈值；不推 GitHub。

## 模块清单

| 模块 | 职责 | 新增/改动 |
|---|---|---|
| `astralpilot/capture/window.py` | 交叉校验不一致时本帧重抓 | 改动 |
| `scripts/capture_real_frame.py` | 采集入口开启 `verify_every=1` | 改动 |
| `scripts/capture_real_target.py` | 入库闸门抽成 `target_observed()` | 改动 |
| `tests/test_capture_contamination_guard.py` | 4 条防污染回归 | 新增 |

## 依赖清单

**不新增任何运行时依赖**。

## 本轮验收清单

1. `python -m pytest tests/test_capture_contamination_guard.py -q` → 4 passed；
2. `python -m pytest -q` → 退出码 0。

## 十倍目标（只写不执行）

语料自带可信度元数据：每帧记录来源窗口标题、抓帧后端、交叉校验结果、是否进过训练、
sha256、标注人与依据；错窗帧这类失败模式就不会再悄悄进库。
