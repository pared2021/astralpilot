# round07 方案（Plan 闸门记录）

## 方向来源

round06 收尾时的候选 **D 四类任务接线**：目标提示词 §1 要求"四类任务跑完一遍的判定"，
而第一屏的「开始」至今只做观察，四个任务入口点了没有任何任务语义。

## 一句话登记

- 假设：把任务链（子目标 + 领域处理器 + 后置条件判定）接进第一屏的「开始（dry-run）」，
  并按目标提示词 §1 的口径逐条判定后置条件，就能得到"任务逻辑到底跑不跑得通"的
  **可复核数据**，而不是"点了个按钮"。
- 最小功能：任务链 dry-run（合成环境）+ 后置条件逐条判定 + 第一屏展示与审计。
- 原始材料：`astralpilot/tasks/{base,daily,mainstory,chest,farming}.py`、
  `astralpilot/runtime/{engine,bootstrap}.py`、`mockgame/env.py`、
  `astralpilot/gui/first_screen.py`。
- 成功判据：
  1. 四类任务都能在合成环境跑完并给出逐条后置条件判定；
  2. 未达成项能逐条点名（宝箱要给出"清单总数 vs 本次开启"的差额）；
  3. 界面与审计一律标注 environment=synthetic、real_input=false（**不得冒充真实任务结果**）；
  4. 底栏仍恰好三个按钮；全程 0 次真实键鼠输入。
- 失败判据：用 mock 结果冒充真实任务结果；判定只给布尔不给数值；
  未达成项说不清差多少；任务链跑挂。
- 独立验证机制：批量跑测脚本（四类任务逐条记录）+ 第一屏证据截图 + headless 行为测试 + 全量回归。

## 模块清单

| 模块 | 职责 | 新增/改动 |
|---|---|---|
| `astralpilot/gui/task_dryrun.py` | 任务链 dry-run + 后置条件判定 + 未达成项点名 | 新增 |
| `astralpilot/gui/first_screen.py` | 「开始」改跑任务链；新增判定面板与审计；左栏加「观察实时窗口」 | 改动 |
| `scripts/capture_first_screen.py` | `--task` 抓任务判定截图 | 改动 |
| `tests/test_first_screen_task.py` | 任务链 GUI 行为测试（4 条） | 新增 |
| `data/reports/round07/run_all_task_dryruns.py` | 四类任务批量跑测（报告脚本） | 新增 |

## 依赖清单

**不新增任何运行时依赖**。

## 本轮验收清单

1. `python data/reports/round07/run_all_task_dryruns.py` → 四类任务逐条判定（JSON + 日志）；
2. `python scripts/capture_first_screen.py --task daily --out data/reports/round07/first_screen_task.png`
   → 任务判定截图；
3. `python -m pytest tests/test_first_screen_task.py tests/test_first_screen.py tests/test_first_screen_import.py -q` → 全过；
4. `python -m pytest -q` → 退出码 0。

## 本轮明确不做

- 不发真实键鼠输入（未授权）；不改界面图与模型；不推 GitHub；
- 不修宝箱/锄大地的步数预算问题（本轮只**测量**并如实报告，属下一轮）；
- 不把合成环境的判定当真实游戏结论。

## 十倍目标（只写不执行）

让四类任务的"跑完一遍"有**统一的可复核口径**：每个任务都声明自己的后置条件
（布尔 + 数值 + 差额），无论跑在合成环境还是真实游戏，都用同一套判定器出结论；
于是"这个任务到底完成了没有"不再依赖人看截图，而是机器可判、第三方可复核。
