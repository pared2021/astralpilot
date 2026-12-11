#!/usr/bin/env python3
"""round35 收尾：填报告实测数字 + 记录用户决定（阈值暂不冻结 / 推送已授权）。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(r"D:\xiix")
ROUND = ROOT / "data/reports/round35"

REGRESSION = (
    "**2063 条 / 0 失败 / 0 错误 / 8 跳过 / 401.21s**"
    "（计数取自 junit XML：data/reports/round35/full_regression.junit.xml；"
    "round34 的 2057 条 + 本轮净增 6 条守卫测试）。"
    "注：PowerShell 重定向写出的 .log 是 UTF-16，且后台 shell 收尾截断了最后一行，"
    "所以计数以 junit 为准；完整退出码证据见完成审计重跑全量后的 "
    "data/reports/objective_completion_audit/pytest.log。"
)

LATENCY = (
    "**同口径 A/B 对照**（16 帧 round13 v2 干净集，产品真实策略、不强制 OCR，"
    "与 round34 同一口径）：闸门开 p50 **25.10ms** / p90 28.28ms / max 549.57ms；"
    "闸门关 p50 **24.77ms** / p90 28.04ms；**p50 差值 +0.33ms**（同机同帧噪声范围内）-> **无延迟回退**。"
    "本轮改动是纯判定分支（无 IO、无模型调用），且该 16 帧在闸门开/关下**行为完全一致**"
    "（changed_frames 为空）。200ms 预算：p50 25.10ms 达标。"
)

report_path = ROUND / "report.md"
text = report_path.read_text(encoding="utf-8")
if text.count("__REGRESSION__") != 1 or text.count("__LATENCY__") != 1:
    raise SystemExit("placeholder count mismatch")
text = text.replace("__REGRESSION__", REGRESSION).replace("__LATENCY__", LATENCY)
report_path.write_text(text, encoding="utf-8")

proposal_path = ROOT / "data/reports/round13/freeze_proposal_v2.json"
proposal = json.loads(proposal_path.read_text(encoding="utf-8"))
proposal["status"] = "deferred_by_user_awaiting_cross_session_corpus"
proposal["user_decision"] = {
    "decided_at": "2026-12-11",
    "decision": "暂不冻结阈值口径，等跨会话真实素材（F）补齐后再定",
    "reason_from_user": "跨会话素材未到之前不接受单会话口径的结论",
    "consequences": [
        "本提案保持未确认状态，阈值不得引用为已冻结。",
        "round35 的双口径数字（弱标签 0.966019 / 人工复核 1.000000）作为待选材料保留，复算脚本：scripts/score_reviewed_labels.py。",
        "下一轮优先级转向 F（跨会话真实素材采集 + 按钮级真值），而不是继续在单会话语料上刷数字。",
    ],
    "recorded_by": "round35",
}
proposal_path.write_text(json.dumps(proposal, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

state_path = ROUND / "round35_state.json"
state = json.loads(state_path.read_text(encoding="utf-8"))
state["phase"] = "complete_local_commit_only"
state["user_decisions"] = {
    "threshold_caliber": {
        "decided_at": "2026-12-11",
        "decision": "暂不冻结，等跨会话素材（F）补齐再定",
        "effect": "冻结提案 status=deferred_by_user_awaiting_cross_session_corpus；阈值不得被当作已冻结",
        "next_priority": "F（跨会话真实素材采集 + 按钮级真值）",
    },
    "github_push": {
        "decided_at": "2026-12-11",
        "decision": "推送到 origin/main",
        "effect": "本轮提交在审计链刷新后推送；github_sync 状态随推送转 synced",
        "scope": "只推本轮相关文件；继承状态文件保持不提交",
    },
}
state["next_candidates"] = [
    {"id": "F", "title": "跨会话真实素材采集（需用户配合）",
     "note": "用户已决定阈值暂不冻结、等他补跨会话素材；本项升为最高优先级（mail / daily_training / daily_reward 真实锚点 + 按钮级真值）"},
    {"id": "G36", "title": "objective_001~004 的历史 gap 清零",
     "note": "按 round34 同法物化不可变快照（哈希一字不改）；纯账本工作，不碰产品行为"},
    {"id": "G38b", "title": "错窗采集帧从评测集里剔除",
     "note": "frame_12 是 IDE 窗口不是游戏画面；剔除前需保留本轮复核记录"},
    {"id": "E", "title": "授权执行端到端",
     "note": "需用户当轮显式授权任务/窗口/时段/输入范围/停止条件"},
]
state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("report placeholders filled; proposal status =", proposal["status"])
