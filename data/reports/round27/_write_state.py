"""round27：写状态文件。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT / "data/reports/round27/round27_state.json"

data = {
    "schema_version": 1,
    "mode": "astralpilot_round_state",
    "round_id": "round27",
    "generated_at": "2026-12-13T12:00:00+08:00",
    "root": "D:\\xiix",
    "status": "structured_refusal_events",
    "phase": "complete_local_commit_only",
    "plan_gate": {
        "passed": True,
        "auto_selected": False,
        "user_confirmed": False,
        "selected": "G23 拒绝原因结构化（人话 + 字段并存）",
        "evidence": "data/reports/round27/plan.md",
    },
    "hypothesis": "安全事件要能被统计就必须有字段；现在只有一句中文，统计口径不稳也无法聚合。",
    "minimal_function": "每次拒绝记结构化明细（keywords/candidate_count/candidate_rects/expected_rects/matched_count/reason），随事件、审计、metrics 三处传。",
    "raw_materials": [
        "astralpilot/tasks/common.py（find_control 拒绝分支）",
        "astralpilot/runtime/engine.py（事件 + metrics）",
        "astralpilot/gui/first_screen.py（审计）",
    ],
    "success_criteria": [
        "事件/审计/metrics 三处都有结构化字段",
        "人话原因仍然保留",
        "合成任务链仍 4/4",
        "全量回归退出码 0",
    ],
    "failure_criteria": ["结构化字段与人话不一致", "字段缺项导致统计口径不完整"],
    "implementation_files": [
        "astralpilot/tasks/base.py",
        "astralpilot/tasks/common.py",
        "astralpilot/runtime/engine.py",
        "astralpilot/gui/first_screen.py",
        "astralpilot/gui/task_dryrun.py",
        "tests/test_ambiguity_refusal.py",
        "tests/test_control_refusal_event.py",
        "data/reports/round27/",
    ],
    "measured_results": {
        "structured_event_fields": [
            "keywords",
            "candidate_count",
            "candidate_rects",
            "expected_rects",
            "matched_count",
            "reason",
        ],
        "refusal_tests": {
            "files": [
                "tests/test_ambiguity_refusal.py",
                "tests/test_refusal_visibility.py",
                "tests/test_control_refusal_event.py",
                "tests/test_gui_dashboard_refusal.py",
            ],
            "passed": 11,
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
            "log": "data/reports/round27/full_regression.log",
            "junit": "data/reports/round27/full_regression.junit.xml",
            "note": "待回填",
        },
    },
    "known_limitations": [
        "真实按钮类模板还没进正式库 -> 真机上暂时不会产生拒绝，这条链仍缺实战数据",
        "目前只记最后一次拒绝的结构化明细（不是全部历史）",
        "真机未验证（需当轮授权）",
        "阈值冻结口径仍待用户确认（freeze_proposal_v2.json）",
    ],
    "safety": {
        "mode": "learning_first_read_only",
        "real_input_authorized": False,
        "keyboard_mouse_input_sent": False,
        "game_window_connected": False,
        "note": "本轮只加结构化字段：未连游戏、未采集、未发送任何输入。",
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
        {"id": "G24", "title": "拒绝历史累计",
         "note": "把每次拒绝都记进列表，支持聚合统计『哪类控件最易被拒』"},
        {"id": "G14", "title": "阈值冻结口径定档",
         "note": "四个阈值都有实测：top-1 0.845（快路径 0.718）/ 按钮召回 1.0（含乐观偏差说明）/ 拒识 0.909 / p50 19.81ms"},
    ],
    "resume": {
        "command": "/goal resume",
        "first_action": "读 data/reports/round27/round27_state.json 与 data/reports/round13/freeze_proposal_v2.json；先确认阈值口径，再选 F / G24。",
    },
}
STATE.parent.mkdir(parents=True, exist_ok=True)
STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print("state written")
