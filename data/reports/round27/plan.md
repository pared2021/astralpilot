# round27 方案（G23）：拒绝原因结构化——从"一句人话"变成可按字段比对的明细

## 1. 现状（observed）

- 拒绝原因的载体是 `ctx.ambiguity_last_reason`（一句拼出来的中文）。
- 审计与统计要回答的问题（"哪类控件、命中几个、期望位置在哪、实际候选在哪"）现在只能靠字符串解析，
  统计口径不稳、也无法做聚合。

## 2. 本轮唯一功能

**拒绝事件结构化**：每次拒绝都记一份明细（keywords / candidate_count / candidate_rects /
expected_rects / matched_count / reason），随事件、审计、metrics 三处一起传。

## 3. 本轮假设

安全事件要能被统计，就得有字段；把"人话"与"字段"同时保留（人话给用户看，字段给机器用），
后续才能做"哪一类控件最容易触发拒绝"这类统计。

## 4. 本轮不做

- 不改门禁/授权口径；不连游戏、不发真实输入、不推 GitHub；
- 不做跨会话采集（F）；不把按钮模板接进正式库。

## 5. 模块清单

| 模块 | 改动 |
|---|---|
| `astralpilot/tasks/base.py` | TaskContext 新增 `ambiguity_last_event`（结构化明细） |
| `astralpilot/tasks/common.py` | 拒绝时写结构化明细（关键词/候选数/候选矩形/期望矩形/命中数） |
| `astralpilot/runtime/engine.py` | 事件与 metrics 都带上结构化字段 |
| `astralpilot/gui/first_screen.py` | 审计写结构化字段（可按字段 grep/统计） |
| `astralpilot/gui/task_dryrun.py` | 结果带 `ambiguity_last_event` |
| `tests/test_ambiguity_refusal.py` / `test_control_refusal_event.py` | 断言结构化字段 |
| `data/reports/round27/` | 方案、报告、状态、证据哈希 |

## 6. 依赖清单

新增运行时依赖 **0 个**。

## 7. 验收清单

1. 拒绝时事件/审计/metrics 三处都有结构化字段；
2. 人话原因仍然保留（用户看得懂）；
3. 合成四类任务链仍 4/4；全量回归退出码 0。

## 8. 判据来源

- 硬线：目标提示词 §1「不可逆操作误触发 = 0」；
- round21–26 的拒绝链路；
- 铁律 5.4：结论挂命令、路径、实测数字。