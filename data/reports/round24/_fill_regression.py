"""round24：回填全量回归与合成任务链结果。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT / "data/reports/round24/round24_state.json"

data = json.loads(STATE.read_text(encoding="utf-8"))
measured = data["measured_results"]
measured["full_regression"] = {
    "tests": 2012,
    "passed": 2004,
    "skipped": 8,
    "failed": 0,
    "errors": 0,
    "seconds": 392.20,
    "exit_code": 0,
    "log": "data/reports/round24/full_regression.log",
    "junit": "data/reports/round24/full_regression.junit.xml",
    "note": "round23 的 2011 + 本轮新增 1 条第一屏事件订阅测试",
}
measured["synthetic_task_chain"] = {
    "environment": "synthetic",
    "daily": "11/11（45.09s）",
    "main_story": "5/5（14.37s）",
    "chest": "3/3（59.03s）",
    "farming": "3/3",
    "passed": 4,
    "unmet_total": 0,
}
STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print("state updated")
