# round28 六节报告（2026-12-13）：拒绝历史累计 + 可聚合统计（G24）

【本轮任务】

- 轮次：`round28`；方向：**G24 —— 让"拒绝"从孤立告警变成可统计的行为数据**。
- 本轮唯一功能：每次拒绝都进 `ctx.ambiguity_events` 历史；新增 `summarize_ambiguity_events()` 聚合
  （total / by_keyword / candidate_count_histogram / max_candidates）；引擎 metrics 与 dry-run 结果都带上。
- 假设：结构化字段的价值在于能被聚合；只存最后一次等于放弃聚合能力。
- 原始材料：round27 的结构化事件、`TaskContext`、引擎 metrics。
- 成功判据：两次拒绝 → 历史 2 条、聚合 by_keyword={"前往": 2}、候选数直方图 {"2": 2}；
  合成任务链仍 4/4；全量回归退出码 0。
- 失败判据：历史不增长或聚合口径错；引擎 import 任务层造成循环依赖。
- 独立验证机制：单测断言历史与聚合 + 既有拒绝测试 + 合成任务链 + 全量回归。

【步骤 1：实现】

```text
astralpilot/tasks/base.py
  TaskContext 新增 ambiguity_events（历史列表）

astralpilot/tasks/common.py
  拒绝时追加历史；新增 summarize_ambiguity_events()（只用结构化字段，不解析人话）

astralpilot/runtime/engine.py
  metrics 带 ambiguity_events / ambiguity_summary（薄封装，避免 runtime import 任务层造成循环依赖）

astralpilot/gui/task_dryrun.py
  结果带 ambiguity_events / ambiguity_summary

tests/test_ambiguity_refusal.py：新增"历史累计 + 聚合"断言
```

- 依赖：**新增运行时依赖 0 个**。

【步骤 2：运行验证】

- **12 条拒绝相关测试通过**（含新增：两次拒绝 → 历史 2 条、by_keyword={"前往": 2}、候选数直方图 {"2": 2}、max_candidates=2）。
- 合成四类任务链：见状态文件。
- 全量回归：见状态文件。

【步骤 3：结果自评】

- 达成了：拒绝事件第一次**可聚合**——"哪类控件最容易被拒""候选数分布""同一个控件被拒几次"都能直接回答。
- 没达成 / 风险：
  1. **真实按钮类模板还没进正式库** → 真机上暂时不会产生拒绝，这条链仍缺实战数据；
  2. 历史**无上限**（一个任务跑很久会累积很多条）——目前每个事件只有几十字节，但长期跑建议加环形上限；
  3. 真机未验证（需当轮授权）。
- 自评：本轮纯可观测性；价值在"以后能回答关于拒绝的问题"。

【步骤 4：问题与修复】

1. **循环依赖**：runtime 直接 import 任务层会形成 tasks→cognition→tasks 的环。
   修法：引擎侧用薄封装函数按需 import（try/except 兜底），聚合逻辑仍只有一份（任务层）。

- 本轮最终结果：状态 **refusal_history_aggregatable**（拒绝可聚合统计）。
- 安全口径不变：只读，**0 次真实键鼠输入**，未连游戏，未推 GitHub。
- 下一轮候选：
  - **F 跨会话真实素材采集**（需用户配合）：补按钮类真实模板与 rect 登记 → 真机上真的会拒绝、这条链才有实战数据；
  - **G25 拒绝历史环形上限**（避免长时间运行累积无界）；
  - **G14 阈值冻结口径定档**。
- 恢复方式：`/goal resume`；恢复后第一动作 = 读 `data/reports/round28/round28_state.json`。