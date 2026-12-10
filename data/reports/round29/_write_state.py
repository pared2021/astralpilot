"""round29：写状态文件。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT / "data/reports/round29/round29_state.json"

data = {
    "schema_version": 1,
    "mode": "astralpilot_round_state",
    "round_id": "round29",
    "generated_at": "2026-12-13T14:00:00+08:00",
    "root": "D:\\xiix",
    "status": "candidate_anchor_pipeline",
    "phase": "complete_local_commit_only",
    "plan_gate": {
        "passed": True,
        "auto_selected": False,
        "user_confirmed": False,
        "selected": "G26 给缺锚点的界面补真实锚点——先量判别力再决定接不接",
        "evidence": "data/reports/round29/plan.md",
    },
    "hypothesis": "界面标题/提示天然排他，但必须实测：有些元素（Enter）在世界帧弹对话时也出现，接进去反而误判。",
    "minimal_function": "裁候选锚点 → 全域 288 帧 ROI 口径量判别力 → 窗口 >= 0.05 才接进界面图，否则明确否掉并留证据。",
    "raw_materials": [
        "round17 的 206 帧弱标注集 + 281 帧 OCR 结果",
        "data/reports/objective_rounds/objective_011_final_handoff/live_session（288 张真实语料）",
    ],
    "success_criteria": [
        "接上的锚点窗口 >= 0.05",
        "被否的候选有证据",
        "无 OCR 快路径 206 帧 148 -> 163",
        "OCR 路径不退化",
        "合成四类任务链 4/4",
        "全量回归退出码 0",
    ],
    "failure_criteria": ["只凭看起来排他就接", "把窗口 0.0005 的候选当成合格"],
    "implementation_files": [
        "data/reports/round29/_probe_candidate_anchors.py",
        "assets/templates/real/esc_menu/（本地素材）",
        "assets/screens/screens.yaml",
        "scripts/build_screen_graph.py",
        "tests/test_real_esc_menu_anchor.py",
        "data/reports/round29/",
    ],
    "measured_results": {
        "candidates": {
            "esc_menu": {
                "text": "设置",
                "rect": [100, 36, 46, 30],
                "positive_frames": 15,
                "positive_min": 0.9934,
                "negative_max": 0.5457,
                "margin": 0.4477,
                "decision": "accepted",
            },
            "dialog": {
                "text": "Enter",
                "rect": [79, 961, 73, 34],
                "positive_frames": 26,
                "positive_min": 1.0,
                "negative_max": 0.9995,
                "margin": 0.0005,
                "decision": "rejected",
                "why": "世界帧里也弹对话提示 -> 接进去会把世界帧判成对话",
            },
        },
        "fast_path_206_frames": {
            "before": "148/206",
            "after": "163/206",
            "esc_menu": "0/15 -> 15/15",
            "dialog": "0/26（候选被否）",
        },
        "ocr_path_206_frames": {"before": "0.84466", "after": None, "note": "待回填"},
        "synthetic_task_chain": {"environment": "synthetic", "passed": None, "unmet_total": None,
                                 "note": "待回填"},
        "full_regression": {
            "tests": None, "passed": None, "skipped": None, "failed": None,
            "errors": None, "seconds": None, "exit_code": None,
            "log": "data/reports/round29/full_regression.log",
            "junit": "data/reports/round29/full_regression.junit.xml",
            "note": "待回填",
        },
    },
    "known_limitations": [
        "dialog 仍认不出（0/26）：需要只在对话态出现的元素（选项框/对话底栏）",
        "无标签帧（82 帧）只能当负样本用，其真实身份未验证",
        "真实素材按 .gitignore 只在本地；干净克隆里这两个界面仍认不出",
        "真机未验证（需当轮授权）",
        "阈值冻结口径仍待用户确认（freeze_proposal_v2.json）",
    ],
    "safety": {
        "mode": "learning_first_read_only",
        "real_input_authorized": False,
        "keyboard_mouse_input_sent": False,
        "game_window_connected": False,
        "note": "本轮只读 + 裁剪本地素材 + 接线：未连游戏、未采集新素材、未发送任何输入。",
    },
    "github_sync": {
        "status": "pending",
        "pushed": False,
        "branch": "main",
        "reason_not_pushed": "推送属外部可见动作，尚未取得用户确认；本地提交已就绪。",
    },
    "next_candidates": [
        {"id": "G27", "title": "dialog 排他锚点",
         "note": "从对话帧里找只在对话态出现的元素（选项框/对话底栏），重跑候选判据"},
        {"id": "F", "title": "跨会话真实素材采集（需用户配合）",
         "note": "补 mail / daily_training / daily_reward 的真实锚点，并独立复测按钮召回"},
        {"id": "G14", "title": "阈值冻结口径定档",
         "note": "四个阈值都有实测：top-1 0.845（快路径 0.718）/ 按钮召回 1.0（含乐观偏差说明）/ 拒识 0.909 / p50 19.81ms"},
    ],
    "resume": {
        "command": "/goal resume",
        "first_action": "读 data/reports/round29/round29_state.json 与 data/reports/round13/freeze_proposal_v2.json；先确认阈值口径，再选 G27 / F。",
    },
}
STATE.parent.mkdir(parents=True, exist_ok=True)
STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print("state written")
