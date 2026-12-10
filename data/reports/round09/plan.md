# round09 方案（Plan 闸门记录）

## 方向来源

round08 收尾候选 **D3 探索逻辑定位**：round08 只给出"卡住"的现象（宝箱 10/12、锄大地 5/6），
没给出原因。本轮要定位到**具体哪一层**，并修掉能修的。

## 一句话登记

- 假设：两个"未通过"未必是探索能力问题——可能是**任务契约/计数口径**与
  **环境清单**对不上；定位方法是同时读三处：任务上报的指标、合成环境真值、世界里还剩什么。
- 最小功能：三处对照探针 + 两处修正（击杀计数口径、宝箱完成条件）+ 四类任务复测。
- 原始材料：`astralpilot/tasks/{chest,farming}.py`、`mockgame/{env,world}.py`、
  `astralpilot/core/config.py`、`astralpilot/gui/task_dryrun.py`。
- 成功判据：
  1. 三处对照能指出差异发生在哪一层（不是猜）；
  2. 能修的修掉，且修完复测判定改变；
  3. 不能修的写清为什么（环境/契约限制）；
  4. 合成环境口径的结论明确标注"不是真实游戏结果"；0 次真实输入。
- 失败判据：只给现象不给层级；为了"通过"而放宽判定口径；改完不复测。
- 独立验证机制：探针（任务指标 vs 环境真值 vs 世界剩余）+ 四类任务复测 + 全量回归。

## 模块清单

| 模块 | 职责 | 新增/改动 |
|---|---|---|
| `data/reports/round09/_d3_localisation.py` | 三处对照探针 | 新增（报告脚本） |
| `astralpilot/tasks/farming.py` | 上报计数与谓词同口径（max(本地, 环境进度)） | 改动 |
| `astralpilot/tasks/chest.py` | 完成条件以清单为准；`max_chests_per_run` 只作单次上限 | 改动 |
| `astralpilot/core/config.py` | `max_chests_per_run` 默认 0（以清单为准） | 改动 |
| `data/reports/round09/run_all_task_dryruns.py` | 四类任务复测 | 新增（报告脚本） |

## 依赖清单

**不新增任何运行时依赖**。

## 本轮验收清单

1. `python data/reports/round09/_d3_localisation.py` → 三处对照；
2. `python data/reports/round09/run_all_task_dryruns.py` → 四类任务复测判定；
3. `python -m pytest -q` → 退出码 0（任务层改动不能破坏既有回归）。

## 本轮明确不做

- 不采集真实素材（需用户配合）；不改阈值；不推 GitHub；
- 不为了让判定好看而放宽后置条件（只改**口径错误**与**契约错配**）。

## 十倍目标（只写不执行）

让每个任务都满足"**上报的数 = 判定的数 = 环境真值**"：
三者一旦一致，界面上的进度就永远不会骗人；
于是"任务到底完成了没有"在任何环境（合成/真实）下都是同一个答案。
