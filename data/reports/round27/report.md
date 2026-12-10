# round27 六节报告（2026-12-13）：拒绝原因结构化（G23）

【本轮任务】

- 轮次：`round27`；方向：**G23 —— 让拒绝事件可按字段统计，而不是靠解析一句中文**。
- 本轮唯一功能：每次拒绝都记一份**结构化明细**（keywords / candidate_count / candidate_rects /
  expected_rects / matched_count / reason），随事件、审计、metrics 三处一起传；人话原因仍然保留。
- 假设：安全事件要能被统计（"哪类控件最容易触发拒绝"）就必须有字段；
  现在只有一句拼出来的中文，统计口径不稳、也无法聚合。
- 原始材料：round21–26 的拒绝链路、`TaskContext`、引擎事件与 metrics。
- 成功判据：事件/审计/metrics 三处都有结构化字段；人话仍在；合成任务链仍 4/4；全量回归退出码 0。
- 失败判据：结构化字段与人话不一致（两处各说各话）；字段缺一项导致统计口径不完整。
- 独立验证机制：单测断言字段（值与数量）+ 既有拒绝测试 + 合成任务链 + 全量回归。

【步骤 1：实现】

```text
astralpilot/tasks/base.py
  TaskContext 新增 ambiguity_last_event（结构化明细）

astralpilot/tasks/common.py
  拒绝时写明细：keywords / candidate_count / candidate_rects / expected_rects / matched_count / reason

astralpilot/runtime/engine.py
  Ev.CONTROL_REFUSED 带结构化字段；任务 metrics 带 ambiguity_last_event

astralpilot/gui/first_screen.py
  control_refused 审计写结构化字段（可按字段 grep / 聚合）

astralpilot/gui/task_dryrun.py
  结果带 ambiguity_last_event

tests/test_ambiguity_refusal.py / test_control_refusal_event.py：断言结构化字段
```

- 依赖：**新增运行时依赖 0 个**。

【步骤 2：运行验证】

- **11 条拒绝相关测试通过**（含新增结构化字段断言：keywords / candidate_count=2 / candidate_rects 长度 2 /
  expected_rects=[[700,800,55,33]] / matched_count=0）。
- 合成四类任务链：见状态文件。
- 全量回归：见状态文件。

【步骤 3：结果自评】

- 达成了：拒绝事件从"人话 + 计数"升级为"人话 + 计数 + 字段"，审计可以按字段聚合，
  例如"最常被拒的关键词""候选数分布""期望位置缺失率"。
- 没达成 / 风险：
  1. **真实按钮类模板还没进正式库** → 真机上暂时不会产生拒绝，这条链仍缺实战数据；
  2. 目前只记**最后一次**拒绝的结构化明细（不是全部历史）；要做聚合需要累计列表；
  3. 真机未验证（需当轮授权）。
- 自评：本轮是纯可观测性改造，不改任何行为；它的价值在"以后能回答关于拒绝的问题"。

【步骤 4：问题与修复】

1. **字段与���话可能各说各话**：结构化明细与 reason 文本在同处生成（同一份候选与期望矩形），
   并由测试断言两者一致（keywords 与 candidate_count 与 reason 里的数字同源）。

- 本轮最终结果：状态 **structured_refusal_events**（拒绝事件可按字段统计）。
- 安全口径不变：只读，**0 次真实键鼠输入**，未连游戏，未推 GitHub。
- 下一轮候选：
  - **F 跨会话真实素材采集**（需用户配合）：补按钮类真实模板与 rect 登记 → 真机上真的会拒绝、这条链才有实战数据；
  - **G24 拒绝历史累计**（把每次拒绝都记进列表，支持聚合统计"哪类控件最易被拒"）；
  - **G14 阈值冻结口径定档**。
- 恢复方式：`/goal resume`；恢复后第一动作 = 读 `data/reports/round27/round27_state.json`。