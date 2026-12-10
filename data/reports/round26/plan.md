# round26 方案（G22）：拒绝计数从"进程级全局"改成"每任务"

## 1. 现状（observed）

- 拒绝计数（round21 起）挂在 `astralpilot/tasks/common.py` 的**模块全局**上。
- 第一屏的 dry-run 与工作台的任务**可能在同一进程各跑各的任务** → 全局计数会互相污染：
  A 任务的一次拒绝会显示在 B 任务的界面上。

## 2. 本轮唯一功能

**把拒绝计数挂到 TaskContext 上（每任务一份）**：find_control 直接写 ctx，引擎按 ctx 增量发事件，
任务结束时把本任务的次数写进 progress.metrics → dry-run / 审计 / 两个界面都读同一份"本任务"的数。

## 3. 本轮假设

计数是任务的属性，不是进程的属性；挂在 ctx 上之后，并行/串行任务互不污染，界面显示的语义也更准确
（"本次任务因为歧义拒绝了几次"）。

## 4. 本轮不做

- 不改门禁/授权口径；不连游戏、不发真实输入、不推 GitHub；
- 不做跨会话采集（F）；不把按钮模板接进正式库。

## 5. 模块清单

| 模块 | 改动 |
|---|---|
| `astralpilot/tasks/base.py` | `TaskContext` 新增 `ambiguity_refusals` / `ambiguity_last_reason` |
| `astralpilot/tasks/common.py` | 删除模块全局；`find_control` 改写 ctx |
| `astralpilot/runtime/engine.py` | 事件发布按 ctx 增量；任务结束把次数写进 metrics |
| `astralpilot/gui/task_dryrun.py` | 结果里的次数改从引擎 metrics 读（不再清零全局） |
| `astralpilot/gui/first_screen.py` | 界面保留本窗口最后一次看到的值（不再读全局） |
| `tests/test_ambiguity_refusal.py` 等 3 个 | 改为按 ctx 断言；新增"两个任务各拒一次互不污染" |
| `data/reports/round26/` | 方案、报告、状态、证据哈希 |

## 6. 依赖清单

新增运行时依赖 **0 个**。

## 7. 验收清单

1. 两个任务的拒绝计数互不影响（新增断言）；
2. 第一屏 / 工作台 / 审计读到的都是"本任务"的数；
3. 合成四类任务链仍 4/4；全量回归退出码 0。

## 8. 判据来源

- 硬线：目标提示词 §1「不可逆操作误触发 = 0」；
- round21–25 的拒绝计数链路；
- 铁律 5.4：结论挂命令、路径、实测数字。