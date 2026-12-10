"""round29：回填全量回归、OCR 路径与合成任务链结果。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT / "data/reports/round29/round29_state.json"

data = json.loads(STATE.read_text(encoding="utf-8"))
measured = data["measured_results"]
measured["ocr_path_206_frames"] = {
    "before": 0.84466,
    "after": 0.917476,
    "correct": "189/206",
    "per_screen": {
        "daily_training": "35/35",
        "dialog": "26/26",
        "map": "22/22",
        "esc_menu": "15/15",
        "travel_stories": "20/30",
        "phone_menu": "47/51",
        "mail": "13/14",
        "task_menu": "11/12",
        "login": "0/1",
    },
    "evidence": "data/reports/round29/eval_weak_206_after_esc.json",
}
measured["synthetic_task_chain"] = {
    "environment": "synthetic",
    "daily": "11/11",
    "main_story": "5/5",
    "chest": "3/3",
    "farming": "3/3",
    "passed": 4,
    "unmet_total": 0,
}
measured["full_regression"] = {
    "tests": 2017,
    "passed": 2009,
    "skipped": 8,
    "failed": 0,
    "errors": 0,
    "seconds": 636.89,
    "exit_code": 0,
    "log": "data/reports/round29/full_regression.log",
    "junit": "data/reports/round29/full_regression.junit.xml",
    "note": "round28 的 2014 + 本轮新增 3 条 esc_menu 锚点测试",
}
STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print("state updated")