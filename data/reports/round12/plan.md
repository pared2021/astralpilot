# round12 方案（Plan 闸门记录）

## 方向来源

round11 收尾候选 **G5 帧级来源元数据**（不需要用户材料）：把"这帧是怎么来的、被校验过没有"
写进语料 manifest，让语料自带可信度元数据（接 round10 的十倍目标）。

## 一句话登记

- 假设：语料若能自证来源（窗口标题、抓帧后端、是否交叉校验、是否重抓、sha256），
  就不必每次靠人肉复核，错窗帧也再也不会悄悄进库。
- 最小功能：把交叉校验状态做成**逐帧字段**并写进 manifest；补回归测试。
- 原始材料：`astralpilot/capture/window.py`、`scripts/capture_real_frame.py`、
  `tests/test_capture_contamination_guard.py`。
- 成功判据：每帧 manifest 记录 cross_checked / regrabbed；已有字段不丢；
  回归测试锁住；全量回归退出码 0。
- 失败判据：只加字段不加测试；改动破坏既有 manifest 字段。
- 独立验证机制：单元测试 + 全量回归。

## 模块清单

| 模块 | 职责 | 新增/改动 |
|---|---|---|
| `astralpilot/capture/window.py` | 暴露本帧 cross_checked / regrabbed | 改动 |
| `scripts/capture_real_frame.py` | `save_capture` 记录这两个字段 | 改动 |
| `tests/test_capture_contamination_guard.py` | 锁住来源字段 | 新增 1 条 |

## 依赖清单

**不新增任何运行时依赖**。

## 本轮验收清单

1. `python -m pytest tests/test_capture_contamination_guard.py -q` → 5 passed；
2. `python -m pytest -q` → 退出码 0。

## 本轮明确不做

- 不采集真实素材；不改阈值；不推 GitHub；不改识别算法。
