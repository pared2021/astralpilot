# round28 方案（G24）：拒绝历史累计 + 可聚合统计

## 1. 现状（observed）

- round27 把拒绝做成了结构化字段，但**只保留最后一次**（`ambiguity_last_event`）。
- 要回答"哪类控件最容易被拒""候选数分布""同一个控件被拒了几次"必须要有**历史**。

## 2. 本轮唯一功能

**每次拒绝都进 `ctx.ambiguity_events` 历史**，并提供 `summarize_ambiguity_events()` 聚合
（total / by_keyword / candidate_count_histogram / max_candidates）；引擎 metrics 与 dry-run 结果都带上历史与聚合。

## 3. 本轮假设

结构化字段的价值在于能被聚合；只存最后一次等于放弃了聚合能力。历史 + 聚合函数（纯字段、不解析人话）
才让"拒绝"从一个孤立的告警变成可统计的行为数据。

## 4. 本轮不做

- 不改门禁/授权口径；不连游戏、不发真实输入、不推 GitHub；
- 不做跨会话采集（F）；不把按钮模板接进正式库。

## 5. 模块清单

| 模块 | 改动 |
|---|---|
| `astralpilot/tasks/base.py` | TaskContext 新增 `ambiguity_events`（历史列表） |
| `astralpilot/tasks/common.py` | 拒绝时追加历史；新增 `summarize_ambiguity_events()`（按关键词/候选数聚合） |
| `astralpilot/runtime/engine.py` | metrics 带历史与聚合（薄封装避免循环依赖） |
| `astralpilot/gui/task_dryrun.py` | 结果带 `ambiguity_events` / `ambiguity_summary` |
| `tests/test_ambiguity_refusal.py` | 新增"历史累计 + 聚合"断言 |
| `data/reports/round28/` | 方案、报告、状态、证据哈希 |

## 6. 依赖清单

新增运行时依赖 **0 个**。

## 7. 验收清单

1. 两次拒绝 → 历史长度 2、聚合 by_keyword={"前往": 2}、候选数直方图 {"2": 2}；
2. 合成四类任务链仍 4/4；全量回归退出码 0。

## 8. 判据来源

- 硬线：目标提示词 §1「不可逆操作误触发 = 0」；
- round27 的结构化事件；
- 铁律 5.4：结论挂命令、路径、实测数字。