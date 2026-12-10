# round08 方案（Plan 闸门记录）

## 方向来源

round07 收尾时的两个候选：**D2 步数预算与探索效率**（判定宝箱/锄大地是"预算不够"还是"逻辑缺陷"），
以及 **F 真实模板采集**的前置工作。F 本身需要用户开着游戏配合，
但**"该采哪些界面"是可以自动算出来的**——这一轮把两件事都往前推：
D2 给出结论（可测量），F 把用户配合成本降到一条命令。

## 一句话登记

- 假设：宝箱/锄大地的"未通过"可以用**步数预算**区分是预算问题还是逻辑问题；
  而"该补哪些真实素材"可以从界面图 + 素材库 + 已采集清单里**自动算出来**，
  不该让用户自己猜。
- 最小功能：① 预算敏感性探针（150/400/800 三档）；② 真实素材缺口规划器 +
  可直接被既有采集脚本消费的清单 + 第一屏一键入口。
- 原始材料：`astralpilot/tasks/{chest,farming}.py`、`astralpilot/gui/task_dryrun.py`、
  `assets/screens/*.yaml`、`assets/templates/real/`、`data/real_frames/*/manifest.json`、
  `scripts/capture_real_checklist.py`、`scripts/import_historical_real_frames.py`。
- 成功判据：
  1. D2 给出**可判读**的结论（预算能救回多少 / 剩下的是不是逻辑上限）；
  2. 缺口计划逐界面列出"有没有 real 锚点 / 有多少真实帧 / 差在哪"；
  3. 生成的清单能通过既有采集脚本的 schema 校验（契约测试）；
  4. 第一屏一键给出缺口摘要 + 可执行命令；
  5. 全程 0 次真实键鼠输入、只读。
- 失败判据：只给"未通过"不给归因；生成的清单采集脚本读不了；
  为了跑得快而跳过 schema 校验。
- 独立验证机制：预算探针三档对照；清单 schema 契约测试（用既有工具的 loader 校验）；
  第一屏按钮的 headless 行为测试；全量回归。

## 模块清单

| 模块 | 职责 | 新增/改动 |
|---|---|---|
| `astralpilot/perception/capture_plan.py` | 真实素材缺口分析 + 清单生成 + 人读摘要 | 新增 |
| `scripts/plan_real_capture.py` | 缺口规划的命令行入口（打印采集命令） | 新增 |
| `astralpilot/gui/first_screen.py` | 左栏「采集计划（缺哪些真实素材）」按钮 | 改动 |
| `tests/test_capture_plan.py` | 契约测试（清单能被采集脚本读；GUI 按钮写计划与审计） | 新增 |
| `data/reports/round08/_budget_probe.py` | 预算敏感性探针（报告脚本） | 新增 |

## 依赖清单

**不新增任何运行时依赖**。

## 本轮验收清单

1. `python scripts/plan_real_capture.py` → 逐界面缺口摘要 + 两条采集命令；
2. `python data/reports/round08/_budget_probe.py` → 三档预算的判定对照；
3. `python -m pytest tests/test_capture_plan.py -q` → 4 passed；
4. `python -m pytest -q` → 退出码 0。

## 本轮明确不做

- 不采集真实素材（需要用户开着游戏配合）；
- 不改任务实现（本轮只**归因**，不盲调参数）；
- 不改阈值、不推 GitHub。

## 十倍目标（只写不执行）

让"补语料"变成**可计算的缺口**：系统自己知道每个界面缺几个真实模板、缺几帧真实画面、
缺哪类按钮锚点，并生成一份机器可执行的采集计划；
于是"识别不准"的根因（是模型不行还是素材不够）永远有答案，不必靠人回忆或猜测。
