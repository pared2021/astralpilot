"""round28：回填全量回归与合成任务链结果。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT / "data/reports/round28/round28_state.json"

data = json.loads(STATE.read_text(encoding="utf-8"))
measured = data["measured_results"]
measured["synthetic_task_chain"] = {
    "environment": "synthetic",
    "daily": "11/11（44.73s）",
    "main_story": "5/5（14.31s）",
    "chest": "3/3（57.79s）",
    "farming": "3/3",
    "passed": 4,
    "unmet_total": 0,
}
measured["full_regression"] = {
    "tests": 2014,
    "passed": 2006,
    "skipped": 8,
    "failed": 0,
    "errors": 0,
    "seconds": 395.27,
    "exit_code": 0,
    "log": "data/reports/round28/full_regression.log",
    "junit": "data/reports/round28/full_regression.junit.xml",
    "note": "round27 的 2013 + 本轮新增 1 条历史聚合测试",
}
STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print("state updated")
