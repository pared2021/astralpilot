"""round23：写状态文件。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT / "data/reports/round23/round23_state.json"

data = {
    "schema_version": 1,
    "mode": "astralpilot_round_state",
    "round_id": "round23",
    "generated_at": "2026-12-13T08:00:00+08:00",
    "root": "D:\\xiix",
    "status": "refusal_evented",
    "phase": "complete_local_commit_only",
    "plan_gate": {
        "passed": True,
        "auto_selected": False,
        "user_confirmed": False,
        "selected": "G19 把『歧义拒绝』接进真实执行路径（事件总线 + 审计）",
        "evidence": "data/reports/round23/plan.md",
    },
    "hypothesis": "硬线相关的『没动作』必须在所有执行路径上可见；事件总线是现成的解耦点，事件化即可。",
    "minimal_function": "引擎在决策阶段发现拒绝次数增长时发布 Ev.CONTROL_REFUSED（次数、原因、界面、任务）。",
    "raw_materials": [
        "astralpilot/core/logger.py（事件总线）",
        "astralpilot/runtime/engine.py（决策阶段）",
        "round21/22 的拒绝计数与第一屏显示",
    ],
    "success_criteria": [
        "拒绝时事件被发布（次数 + 原因 + 界面 + 任务）",
        "没有拒绝就不发事件",
        "合成任务链仍 4/4",
        "全量回归退出码 0",
    ],
    "failure_criteria": ["每步都发事件（噪音）", "事件里缺关键字段（无法审计）"],
    "implementation_files": [
        "astralpilot/core/logger.py",
        "astralpilot/runtime/engine.py",
        "tests/test_control_refusal_event.py",
        "data/reports/round23/",
    ],
    "measured_results": {
        "new_tests": {
            "file": "tests/test_control_refusal_event.py",
            "cases": 3,
            "passed": 3,
            "cases_detail": [
                "拒绝时事件被发布且字段齐全（refusals/last_reason/screen_id/task_id）",
                "没有拒绝时不发事件（不制造噪音）",
                "事件名 Ev.CONTROL_REFUSED 已登记",
            ],
        },
        "event": {
            "name": "control_refused",
            "data_fields": ["refusals", "last_reason", "screen_id", "task_id", "level"],
        },
        "synthetic_task_chain": {"environment": "synthetic", "passed": None, "unmet_total": None,
                                 "note": "待回填"},
        "full_regression": {
            "tests": None, "passed": None, "skipped": None, "failed": None,
            "errors": None, "seconds": None, "exit_code": None,
            "log": "data/reports/round23/full_regression.log",
            "junit": "data/reports/round23/full_regression.junit.xml",
            "note": "待回填",
        },
    },
    "known_limitations": [
        "事件还没有默认消费者：第一屏目前直接读计数，没订阅事件 → 真实执行路径的拒绝还没显示到第一屏（下一步 G20）",
        "计数是进程级模块全局（多任务并行会互相干扰；本项目单任务串行，暂可接受）",
        "真实环境未验证（需当轮授权）",
        "阈值冻结口径仍待用户确认（freeze_proposal_v2.json）",
    ],
    "safety": {
        "mode": "learning_first_read_only",
        "real_input_authorized": False,
        "keyboard_mouse_input_sent": False,
        "game_window_connected": False,
        "note": "本轮只加事件与单测：未连游戏、未采集、未发送任何输入。",
    },
    "github_sync": {
        "status": "pending",
        "pushed": False,
        "branch": "main",
        "reason_not_pushed": "推送属外部可见动作，尚未取得用户确认；本地提交已就绪。",
    },
    "next_candidates": [
        {"id": "G20", "title": "第一屏订阅拒绝事件",
         "note": "让真实执行路径的拒绝也显示到第一屏（现在只有 dry-run/观察路径显示）"},
        {"id": "F", "title": "跨会话真实素材采集（需用户配合）",
         "note": "补按钮类真实模板与 rect 登记 → 拒绝闸在真机上也生效；同时独立复测按钮召回"},
        {"id": "G14", "title": "阈值冻结口径定档",
         "note": "四个阈值都有实测：top-1 0.845（快路径 0.718）/ 按钮召回 1.0（含乐观偏差说明）/ 拒识 0.909 / p50 19.81ms"},
    ],
    "resume": {
        "command": "/goal resume",
        "first_action": "读 data/reports/round23/round23_state.json 与 data/reports/round13/freeze_proposal_v2.json；先确认阈值口径，再选 G20 / F。",
    },
}
STATE.parent.mkdir(parents=True, exist_ok=True)
STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print("state written")
