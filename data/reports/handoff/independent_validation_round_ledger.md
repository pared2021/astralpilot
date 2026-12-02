# 目标内轮次账本独立代码审查

审查时间：2026-11-28
审查方式：未参与实现的独立 Agent，只读审查并运行聚焦测试。
聚焦测试：46 passed in 7.99s（审查时快照）。

## 首轮发现

1. 高：账本总体失败时，四项流程子检查仍可能全部 passed。
2. 高：缺失或非法轮次字段可绕过淘汰触发器，未知记录被静默忽略。
3. 高：preview 审计覆盖正式 run.json，导致最终审计与 handoff 绑定失效。
4. 中：handoff 校验器不强制要求新账本、审计器、审计报告和测试绑定。
5. 中：56 个历史 iteration 只统计数量，不校验冻结清单和哈希。
6. 中：代码和测试工件只检查存在性，没有哈希绑定。

## 修复与复验

1. 完成审计以 `round_report.status == failed` 为四项共同门禁；增加 `ledger_ok=true` 但 `passed=false` 的负对照。
2. 严格校验 record_type、sequence 整数、result 枚举、reproducible_improvement 布尔、failure_root 和 elimination_record_path；未知记录拒绝。
3. 非正式报告使用独立 run 元数据文件名；新增 preview 不覆盖正式 run.json 测试。
4. handoff 强制五个新证据角色，并只读重算账本，核对状态、账本/目标哈希、轮次集合和历史数量；增加角色删除与语义篡改负对照。
5. 新增 `data/reports/historical_iteration_manifest.json`，冻结 56 个历史 summary 的路径和 SHA-256；删除或篡改任一文件即失败。
6. 新轮次所有 code/test/log 工件均要求 SHA-256；旧三轮缺少当时逐文件快照，使用 `legacy_unverified` 明确标为 partial，不伪造历史哈希。

## 复验结果

- 强化后的账本、完成审计和 handoff 聚焦回归：60 passed。
- Ruff：All checks passed。
- 生产账本：4 轮，1 passed、3 partial、0 failed；partial 仅来自旧三轮逐文件历史哈希缺失。
- 56 个历史 iteration 冻结清单复验通过。
- 总目标范围未缩减，真实语料、确认真实导入、真实模型评测和真实任务闭环仍未完成。

## 边界

本次独立审查验证的是工程审计与交接正确性，不是真实游戏能力。干净 Windows Runner、真实独立语料和真实任务闭环仍未独立验证。
