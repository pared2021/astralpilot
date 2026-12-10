"""round28：写状态文件。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT / "data/reports/round28/round28_state.json"

data = {
    "schema_version": 1,
    "mode": "astralpilot_round_state",
    "round_id": "round28",
    "generated_at": "2026-12-13T13:00:00+08:00",
    "root": "D:\\xiix",
    "status": "refusal_history_aggregatable",
    "phase": "complete_local_commit_only",
    "plan_gate": {
        "passed": True,
        "auto_selected": False,
        "user_confirmed": False,
        "selected": "G24 拒绝历史累计 + 可聚合统计",
        "evidence": "data/reports/round28/plan.md",
    },
    "hypothesis": "结构化字段的价值在于能被聚合；只存最后一次等于放弃聚合能力。",
    "minimal_function": "每次拒绝进 ctx.ambiguity_events 历史；新增 summarize_ambiguity_events() 聚合；metrics 与 dry-run 结果带上。",
    "raw_materials": [
        "astralpilot/tasks/common.py（拒绝分支 + 聚合函数）",
        "astralpilot/tasks/base.py（TaskContext）",
        "astralpilot/runtime/engine.py（metrics）",
    ],
    "success_criteria": [
        "历史累计并可聚合（by_keyword / 候选数直方图）",
        "合成任务链仍 4/4",
        "全量回归退出码 0",
    ],
    "failure_criteria": ["历史不增长或聚合口径错", "引擎 import 任务层造成循环依赖"],
    "implementation_files": [
        "astralpilot/tasks/base.py",
        "astralpilot/tasks/common.py",
        "astralpilot/runtime/engine.py",
        "astralpilot/gui/task_dryrun.py",
        "tests/test_ambiguity_refusal.py",
        "data/reports/round28/",
    ],
    "measured_results": {
        "aggregation_fields": [
            "total",
            "by_keyword",
            "candidate_count_histogram",
            "max_candidates",
        ],
        "refusal_tests": {
            "files": [
                "tests/test_ambiguity_refusal.py",
                "tests/test_refusal_visibility.py",
                "tests/test_control_refusal_event.py",
                "tests/test_gui_dashboard_refusal.py",
            ],
            "passed": 12,
            "new_assertion": "两次拒绝 -> 历史 2 条、by_keyword={'前往': 2}、直方图 {'2': 2}、max_candidates=2",
        },
        "synthetic_task_chain": {
            "environment": "synthetic",
            "passed": None,
            "unmet_total": None,
            "note": "待回填",
        },
        "full_regression": {
            "tests": None, "passed": None, "skipped": None, "failed": None,
            "errors": None, "seconds": None, "exit_code": None,
            "log": "data/reports/round28/full_regression.log",
            "junit": "data/reports/round28/full_regression.junit.xml",
            "note": "待回填",
        },
    },
    "known_limitations": [
        "真实按钮类模板还没进正式库 -> 真机上暂时不会产生拒绝，这条链仍缺实战数据",
        "拒绝历史无上限（长时间运行会累积）——建议加环形上限",
        "真机未验证（需当轮授权）",
        "阈值冻结口径仍待用户确认（freeze_proposal_v2.json）",
    ],
    "safety": {
        "mode": "learning_first_read_only",
        "real_input_authorized": False,
        "keyboard_mouse_input_sent": False,
        "game_window_connected": False,
        "note": "本轮只加历史与聚合：未连游戏、未采集、未发送任何输入。",
    },
    "github_sync": {
        "status": "pending",
        "pushed": False,
        "branch": "main",
        "reason_not_pushed": "推送属外部可见动作，尚未取得用户确认；本地提交已就绪。",
    },
    "next_candidates": [
        {"id": "F", "title": "跨会话真实素材采集（需用户配合）",
         "note": "补按钮类真实模板与 rect 登记 -> 真机上真的会拒绝、这条链才有实战数据"},
        {"id": "G25", "title": "拒绝历史环形上限",
         "note": "长时间运行时限制历史条数，避免无界增长"},
        {"id": "G14", "title": "阈值冻结口径定档",
         "note": "四个阈值都有实测：top-1 0.845（快路径 0.718）/ 按钮召回 1.0（含乐观偏差说明）/ 拒识 0.909 / p50 19.81ms"},
    ],
    "resume": {
        "command": "/goal resume",
        "first_action": "读 data/reports/round28/round28_state.json 与 data/reports/round13/freeze_proposal_v2.json；先确认阈值口径，再选 F / G25。",
    },
}
STATE.parent.mkdir(parents=True, exist_ok=True)
STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print("state written")
