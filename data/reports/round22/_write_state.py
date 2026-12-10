"""round22：写状态文件。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT / "data/reports/round22/round22_state.json"

data = {
    "schema_version": 1,
    "mode": "astralpilot_round_state",
    "round_id": "round22",
    "generated_at": "2026-12-13T07:00:00+08:00",
    "root": "D:\\xiix",
    "status": "refusals_visible",
    "phase": "complete_local_commit_only",
    "plan_gate": {
        "passed": True,
        "auto_selected": False,
        "user_confirmed": False,
        "selected": "G18 把『歧义拒绝』暴露到第一屏与审计",
        "evidence": "data/reports/round22/plan.md",
    },
    "hypothesis": "安全相关的『没动作』必须和『有动作』一样可见；放进第一屏状态面板 + 审计字段后，用户才能自己复核硬线。",
    "minimal_function": "第一屏状态面板新增『安全拒绝』行（次数 + 最近原因），dry-run 结果与审计同步带这两个字段，计数按每轮清零。",
    "raw_materials": [
        "astralpilot/tasks/common.py（round21 的拒绝计数）",
        "astralpilot/gui/first_screen.py（状态面板）",
        "astralpilot/gui/task_dryrun.py（结果结构）",
    ],
    "success_criteria": [
        "第一屏出现『安全拒绝』行（截图证据）",
        "dry-run 结果与审计带次数与原因",
        "计数按每轮清零",
        "全量回归退出码 0",
    ],
    "failure_criteria": ["计数变成永久累计", "界面行缺失或读不到"],
    "implementation_files": [
        "astralpilot/tasks/common.py",
        "astralpilot/gui/task_dryrun.py",
        "astralpilot/gui/first_screen.py",
        "tests/test_refusal_visibility.py",
        "data/reports/round22/",
    ],
    "measured_results": {
        "gui_evidence": {
            "file": "data/reports/round22/first_screen_refusals.png",
            "visible_row": "安全拒绝  0 次（同名控件歧义，未点击）",
            "panel_height_before": 892,
            "panel_height_after": 915,
        },
        "new_tests": {
            "file": "tests/test_refusal_visibility.py",
            "cases": 3,
            "passed": 3,
            "focused_regression": "test_refusal_visibility + test_ambiguity_refusal + test_first_screen = 15 passed",
        },
        "synthetic_task_chain": {"environment": "synthetic", "passed": None, "unmet_total": None,
                                 "note": "待回填"},
        "full_regression": {
            "tests": None, "passed": None, "skipped": None, "failed": None,
            "errors": None, "seconds": None, "exit_code": None,
            "log": "data/reports/round22/full_regression.log",
            "junit": "data/reports/round22/full_regression.junit.xml",
            "note": "待回填",
        },
    },
    "known_limitations": [
        "只统计 dry-run 与观察路径：真实执行路径（授权后真机）的拒绝仍在日志里，尚未接运行时事件总线",
        "计数是进程级模块全局（多任务并行会互相干扰；本项目单任务串行，暂可接受）",
        "拒绝原因文本较长，状态面板留白变多（截图可见）",
        "真实环境未验证（需当轮授权）",
        "阈值冻结口径仍待用户确认（freeze_proposal_v2.json）",
    ],
    "safety": {
        "mode": "learning_first_read_only",
        "real_input_authorized": False,
        "keyboard_mouse_input_sent": False,
        "game_window_connected": False,
        "note": "本轮只改统计与界面显示：未连游戏、未采集、未发送任何输入。",
    },
    "github_sync": {
        "status": "pending",
        "pushed": False,
        "branch": "main",
        "reason_not_pushed": "推送属外部可见动作，尚未取得用户确认；本地提交已就绪。",
    },
    "next_candidates": [
        {"id": "F", "title": "跨会话真实素材采集（需用户配合）",
         "note": "补按钮类真实模板与 rect 登记 → 拒绝闸在真机上也生效；同时独立复测按钮召回"},
        {"id": "G19", "title": "真实执行路径的拒绝事件",
         "note": "把拒绝接到运行时事件总线与审计事件（现在只有 dry-run/观察路径接了）"},
        {"id": "G14", "title": "阈值冻结口径定档",
         "note": "四个阈值都有实测：top-1 0.845（快路径 0.718）/ 按钮召回 1.0（含乐观偏差说明）/ 拒识 0.909 / p50 19.81ms"},
    ],
    "resume": {
        "command": "/goal resume",
        "first_action": "读 data/reports/round22/round22_state.json 与 data/reports/round13/freeze_proposal_v2.json；先确认阈值口径，再选 F / G19。",
    },
}
STATE.parent.mkdir(parents=True, exist_ok=True)
STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print("state written")
