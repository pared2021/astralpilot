"""round26：写状态文件。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT / "data/reports/round26/round26_state.json"

data = {
    "schema_version": 1,
    "mode": "astralpilot_round_state",
    "round_id": "round26",
    "generated_at": "2026-12-13T11:00:00+08:00",
    "root": "D:\\xiix",
    "status": "per_task_refusal_counter",
    "phase": "complete_local_commit_only",
    "plan_gate": {
        "passed": True,
        "auto_selected": False,
        "user_confirmed": False,
        "selected": "G22 拒绝计数从进程级全局改成每任务",
        "evidence": "data/reports/round26/plan.md",
    },
    "hypothesis": "计数是任务的属性、不是进程的属性；挂到 ctx 上后并行/串行任务互不污染，界面语义也更准确。",
    "minimal_function": "拒绝计数搬到 TaskContext；引擎按 ctx 增量发事件；任务结束把次数写进 metrics。",
    "raw_materials": [
        "astralpilot/tasks/base.py（TaskContext）",
        "astralpilot/tasks/common.py（find_control）",
        "astralpilot/runtime/engine.py（事件 + metrics）",
    ],
    "success_criteria": [
        "两个任务的拒绝计数互不影响",
        "第一屏 / 工作台 / 审计读到的都是本任务的数",
        "合成任务链仍 4/4",
        "全量回归退出码 0",
    ],
    "failure_criteria": ["计数丢失或永远为 0", "删全局后有残留引用导致运行期报错"],
    "implementation_files": [
        "astralpilot/tasks/base.py",
        "astralpilot/tasks/common.py",
        "astralpilot/runtime/engine.py",
        "astralpilot/gui/task_dryrun.py",
        "astralpilot/gui/first_screen.py",
        "tests/test_ambiguity_refusal.py",
        "tests/test_refusal_visibility.py",
        "tests/test_control_refusal_event.py",
        "data/reports/round26/",
    ],
    "measured_results": {
        "refusal_tests": {
            "files": [
                "tests/test_ambiguity_refusal.py",
                "tests/test_refusal_visibility.py",
                "tests/test_control_refusal_event.py",
                "tests/test_gui_dashboard_refusal.py",
            ],
            "passed": 11,
            "new_assertion": "两个任务各拒一次 -> 各自 ctx.ambiguity_refusals == 1（互不污染）",
        },
        "leftover_global_references": 0,
        "synthetic_task_chain": {
            "environment": "synthetic",
            "daily": "11/11",
            "main_story": "5/5",
            "chest": "3/3",
            "farming": "3/3",
            "passed": 4,
            "unmet_total": 0,
        },
        "full_regression": {
            "tests": None, "passed": None, "skipped": None, "failed": None,
            "errors": None, "seconds": None, "exit_code": None,
            "log": "data/reports/round26/full_regression.log",
            "junit": "data/reports/round26/full_regression.junit.xml",
            "note": "待回填",
        },
    },
    "known_limitations": [
        "真实按钮类模板还没进正式库 -> 真机上暂时不会产生拒绝，这条链仍缺实战数据",
        "计数是任务内累计（一个任务跑很久会一直涨）——符合『本次任务』语义",
        "真机未验证（需当轮授权）",
        "阈值冻结口径仍待用户确认（freeze_proposal_v2.json）",
    ],
    "safety": {
        "mode": "learning_first_read_only",
        "real_input_authorized": False,
        "keyboard_mouse_input_sent": False,
        "game_window_connected": False,
        "note": "本轮只改计数归属：未连游戏、未采集、未发送任何输入。",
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
        {"id": "G23", "title": "拒绝原因结构化",
         "note": "把命中数/期望位置拆成独立字段，便于统计与审计比对"},
        {"id": "G14", "title": "阈值冻结口径定档",
         "note": "四个阈值都有实测：top-1 0.845（快路径 0.718）/ 按钮召回 1.0（含乐观偏差说明）/ 拒识 0.909 / p50 19.81ms"},
    ],
    "resume": {
        "command": "/goal resume",
        "first_action": "读 data/reports/round26/round26_state.json 与 data/reports/round13/freeze_proposal_v2.json；先确认阈值口径，再选 F / G23。",
    },
}
STATE.parent.mkdir(parents=True, exist_ok=True)
STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print("state written")
