"""round25：写状态文件。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT / "data/reports/round25/round25_state.json"

data = {
    "schema_version": 1,
    "mode": "astralpilot_round_state",
    "round_id": "round25",
    "generated_at": "2026-12-13T10:00:00+08:00",
    "root": "D:\\xiix",
    "status": "refusal_shown_in_both_uis",
    "phase": "complete_local_commit_only",
    "plan_gate": {
        "passed": True,
        "auto_selected": False,
        "user_confirmed": False,
        "selected": "G21 工作台也展示『安全拒绝』",
        "evidence": "data/reports/round25/plan.md",
    },
    "hypothesis": "拒绝事件是运行时一等公民，就该在两个界面都有落点；首页是用户开游戏前最常看的地方。",
    "minimal_function": "工作台首页消费 control_refused 事件：状态卡片新增『安全拒绝』行（次数 + tooltip 原因）。",
    "raw_materials": [
        "astralpilot/gui/bridge.py（BusBridge 已映射 control_refused）",
        "astralpilot/gui/pages/dashboard.py（首页状态卡片）",
        "round23/24 的事件与第一屏订阅",
    ],
    "success_criteria": [
        "发布事件 -> 工作台首页『安全拒绝』行更新（次数 + 原因 tooltip）",
        "合成任务链仍 4/4",
        "全量回归退出码 0",
    ],
    "failure_criteria": ["事件订阅后首页不更新", "影响其它页面"],
    "implementation_files": [
        "astralpilot/gui/pages/dashboard.py",
        "tests/test_gui_dashboard_refusal.py",
        "data/reports/round25/",
    ],
    "measured_results": {
        "new_tests": {
            "file": "tests/test_gui_dashboard_refusal.py",
            "cases_added": 1,
            "focused_regression": "test_gui_dashboard_refusal + test_gui_dashboard = 4 passed",
        },
        "refusal_consumers": {
            "first_screen": "round22/24：计数行 + 事件订阅",
            "workspace_dashboard": "round25：状态卡片第 10 行 + tooltip",
            "audit": "control_refused 审计事件",
        },
        "synthetic_task_chain": {
            "environment": "synthetic",
            "daily": "11/11（46.45s）",
            "main_story": "5/5（13.60s）",
            "chest": "3/3（59.00s）",
            "farming": "3/3（102.62s）",
            "passed": 4,
            "unmet_total": 0,
        },
        "full_regression": {
            "tests": None, "passed": None, "skipped": None, "failed": None,
            "errors": None, "seconds": None, "exit_code": None,
            "log": "data/reports/round25/full_regression.log",
            "junit": "data/reports/round25/full_regression.junit.xml",
            "note": "待回填",
        },
    },
    "known_limitations": [
        "计数仍是进程级全局（多任务并行会互相干扰；本项目单任务串行可接受）",
        "真实按钮类模板还没进正式库 -> 真机上暂时不会产生拒绝，这条链仍缺实战数据",
        "真机未验证（需当轮授权）",
        "阈值冻结口径仍待用户确认（freeze_proposal_v2.json）",
    ],
    "safety": {
        "mode": "learning_first_read_only",
        "real_input_authorized": False,
        "keyboard_mouse_input_sent": False,
        "game_window_connected": False,
        "note": "本轮只改工作台页面与单测：未连游戏、未采集、未发送任何输入。",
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
        {"id": "G22", "title": "拒绝计数做成每任务而非进程级",
         "note": "把计数挂到 TaskContext/引擎状态，避免并行互相干扰"},
        {"id": "G14", "title": "阈值冻结口径定档",
         "note": "四个阈值都有实测：top-1 0.845（快路径 0.718）/ 按钮召回 1.0（含乐观偏差说明）/ 拒识 0.909 / p50 19.81ms"},
    ],
    "resume": {
        "command": "/goal resume",
        "first_action": "读 data/reports/round25/round25_state.json 与 data/reports/round13/freeze_proposal_v2.json；先确认阈值口径，再选 F / G22。",
    },
}
STATE.parent.mkdir(parents=True, exist_ok=True)
STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print("state written")
