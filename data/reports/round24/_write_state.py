"""round24：写状态文件。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT / "data/reports/round24/round24_state.json"

data = {
    "schema_version": 1,
    "mode": "astralpilot_round_state",
    "round_id": "round24",
    "generated_at": "2026-12-13T09:00:00+08:00",
    "root": "D:\\xiix",
    "status": "refusal_loop_closed",
    "phase": "complete_local_commit_only",
    "plan_gate": {
        "passed": True,
        "auto_selected": False,
        "user_confirmed": False,
        "selected": "G20 第一屏订阅拒绝事件——真实执行路径的『没动作』也显示出来",
        "evidence": "data/reports/round24/plan.md",
    },
    "hypothesis": "拒绝事件已经有了，只差消费者；按仓库既有范式（回调只 emit Signal、控件更新回主线程）接上即可。",
    "minimal_function": "第一屏订阅 Ev.CONTROL_REFUSED，收到就更新『安全拒绝』行并写审计；BusBridge 同步加映射。",
    "raw_materials": [
        "astralpilot/core/logger.py（事件总线）",
        "astralpilot/gui/bridge.py（既有桥接范式）",
        "round22 的『安全拒绝』行、round23 的事件",
    ],
    "success_criteria": [
        "发布事件 -> 第一屏行更新（次数 + 原因）并写审计",
        "关闭窗口后不再收到事件（退订）",
        "合成任务链仍 4/4",
        "全量回归退出码 0",
    ],
    "failure_criteria": ["跨线程直接改控件（会崩）", "退订遗漏（关窗后仍回调）"],
    "implementation_files": [
        "astralpilot/gui/first_screen.py",
        "astralpilot/gui/bridge.py",
        "tests/test_refusal_visibility.py",
        "data/reports/round24/",
    ],
    "measured_results": {
        "new_tests": {
            "file": "tests/test_refusal_visibility.py",
            "cases_added": 1,
            "focused_regression": "test_refusal_visibility + test_control_refusal_event = 7 passed",
        },
        "refusal_visibility_chain": {
            "round21": "拒绝（find_control 返回 None + 计数）",
            "round22": "计数显示到第一屏（dry-run / 观察路径）",
            "round23": "运行时事件 Ev.CONTROL_REFUSED（真实执行路径）",
            "round24": "第一屏订阅事件 -> 三条路径都可见",
        },
        "synthetic_task_chain": {"environment": "synthetic", "passed": None, "unmet_total": None,
                                 "note": "待回填"},
        "full_regression": {
            "tests": None, "passed": None, "skipped": None, "failed": None,
            "errors": None, "seconds": None, "exit_code": None,
            "log": "data/reports/round24/full_regression.log",
            "junit": "data/reports/round24/full_regression.junit.xml",
            "note": "待回填",
        },
    },
    "known_limitations": [
        "工作台（十页签）只加了事件映射，还没有页面消费并展示它（第一屏已是产品主界面）",
        "计数是进程级模块全局（多任务并行会互相干扰；本项目单任务串行可接受）",
        "真实按钮类模板还没进正式库 -> 真机上暂时不会产生拒绝，这条链暂无实战数据",
        "真实环境未验证（需当轮授权）",
        "阈值冻结口径仍待用户确认（freeze_proposal_v2.json）",
    ],
    "safety": {
        "mode": "learning_first_read_only",
        "real_input_authorized": False,
        "keyboard_mouse_input_sent": False,
        "game_window_connected": False,
        "note": "本轮只改界面订阅与单测：未连游戏、未采集、未发送任何输入。",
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
        {"id": "G21", "title": "工作台也展示拒绝",
         "note": "把 BusBridge 的 control_refused 事件接到某个页面"},
        {"id": "G14", "title": "阈值冻结口径定档",
         "note": "四个阈值都有实测：top-1 0.845（快路径 0.718）/ 按钮召回 1.0（含乐观偏差说明）/ 拒识 0.909 / p50 19.81ms"},
    ],
    "resume": {
        "command": "/goal resume",
        "first_action": "读 data/reports/round24/round24_state.json 与 data/reports/round13/freeze_proposal_v2.json；先确认阈值口径，再选 F / G21。",
    },
}
STATE.parent.mkdir(parents=True, exist_ok=True)
STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print("state written")
