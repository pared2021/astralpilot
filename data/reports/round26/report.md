# round26 六节报告（2026-12-13）：拒绝计数从"进程级全局"改成"每任务"（G22）

【本轮任务】

- 轮次：`round26`；方向：**G22 —— 计数是任务的属性，不是进程的属性**。
- 本轮唯一功能：把"同名控件歧义拒绝点击"的计数从模块全局搬到 **TaskContext**（每任务一份），
  引擎按 ctx 增量发事件，任务结束把次数写进 progress.metrics → 第一屏 / 工作台 / 审计读到的都是"本任务"的数。
- 假设：第一屏的 dry-run 与工作台的任务**可能在同一进程各跑各的任务**；用进程级全局时，
  A 任务的一次拒绝会显示在 B 任务的界面上 —— 计数语义错、且可能误导对硬线的判断。
- 原始材料：round21–25 的拒绝计数链路、`TaskContext`、`runtime/engine.py` 的 metrics。
- 成功判据：两个任务的拒绝计数互不影响；界面/审计读到的都是本任务的数；合成任务链仍 4/4；全量回归退出码 0。
- 失败判据：计数丢失或永远为 0；删全局后有残留引用导致运行期报错。
- 独立验证机制：4 条针对性单测（含"两任务互不污染"）+ 既有 GUI/任务层测试 + 合成任务链 + 全量回归。

【步骤 1：实现】

```text
astralpilot/tasks/base.py
  TaskContext 新增 ambiguity_refusals / ambiguity_last_reason（每任务一份）

astralpilot/tasks/common.py
  删除模块全局 AMBIGUOUS_REFUSALS / LAST_REFUSAL_REASON 与 ambiguity_stats/reset_ambiguity_stats
  find_control 的拒绝分支改为写 ctx

astralpilot/runtime/engine.py
  事件发布按 ctx 增量（_publish_control_refusal(..., ctx)）
  任务结束的 metrics 新增 ambiguity_refusals / ambiguity_last_reason

astralpilot/gui/task_dryrun.py
  结果里的次数改从引擎 metrics 读（不再清零全局）

astralpilot/gui/first_screen.py
  界面保留本窗口最后一次看到的值（不再读全局）

tests/test_ambiguity_refusal.py 等 3 个：改为按 ctx 断言；新增"两任务各拒一次互不污染"
```

- 依赖：**新增运行时依赖 0 个**。

【步骤 2：运行验证】

- **11 条相关测试通过**（拒绝口径 4 + 可见性 3 + 事件 3 + 工作台 1）。
- **新增断言**：两个任务各拒一次 → 各自 `ctx.ambiguity_refusals == 1`，互不污染。
- 全仓检索 `ambiguity_stats` / `AMBIGUOUS_REFUSALS` 等旧全局名 → **0 命中**（没有残留引用）。
- **合成环境四类任务链**：见状态文件。
- **全量回归**：见状态文件。

【步骤 3：结果自评】

- 达成了：拒绝计数的**语义**修正为"本次任务"；并行/串行任务互不污染；
  界面与审计读的是同一份数据（引擎 metrics），不再有"两个界面各读各的"风险。
- 没达成 / 风险：
  1. **真实按钮类模板还没进正式库** → 真机上暂时不会产生拒绝，这条链仍缺实战数据；
  2. 计数仍是**任务内**累计（一个任务跑很久时会一直涨）——这符合"本次任务"的语义；
  3. 真机未验证（需当轮授权）。
- 自评：本轮修的是一个"看起来只是风格问题、实际会误导硬线判断"的计数语义问题。

【步骤 4：问题与修复】

1. **删全局后有残留引用**：引擎、dry-run、第一屏三处都读了全局 → 全部改为 ctx/metrics 驱动；
   用全仓检索确认无残留（旧名 0 命中）。
2. **计数曾被清零两次**：round22 放在读取之后（永远 0）、round22 又在任务开始清零（进程级）→
   本轮彻底移除清零动作，计数随任务上下文自然开始于 0。

- 本轮最终结果：状态 **per_task_refusal_counter**（拒绝计数按任务隔离）。
- 安全口径不变：只读，**0 次真实键鼠输入**，未连游戏，未推 GitHub。
- 下一轮候选：
  - **F 跨会话真实素材采集**（需用户配合）：补按钮类真实模板与 rect 登记 → 真机上真的会拒绝、这条链才有实战数据；
  - **G23 拒绝原因的结构化**（把命中数/期望位置拆成字段，便于统计与审计比对）；
  - **G14 阈值冻结口径定档**。
- 恢复方式：`/goal resume`；恢复后第一动作 = 读 `data/reports/round26/round26_state.json`。