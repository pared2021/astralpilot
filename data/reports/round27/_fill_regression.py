"""round27：回填全量回归与合成任务链结果。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT / "data/reports/round27/round27_state.json"

data = json.loads(STATE.read_text(encoding="utf-8"))
measured = data["measured_results"]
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
    "tests": 2013,
    "passed": 2005,
    "skipped": 8,
    "failed": 0,
    "errors": 0,
    "seconds": 431.03,
    "exit_code": 0,
    "log": "data/reports/round27/full_regression.log",
    "junit": "data/reports/round27/full_regression.junit.xml",
    "note": "与 round26 同为 2013 条（本轮只加字段，测试数量不变）",
}
STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print("state updated")
