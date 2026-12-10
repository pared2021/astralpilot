"""round23：回填全量回归与合成任务链结果。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT / "data/reports/round23/round23_state.json"

data = json.loads(STATE.read_text(encoding="utf-8"))
measured = data["measured_results"]
measured["full_regression"] = {
    "tests": 2011,
    "passed": 2003,
    "skipped": 8,
    "failed": 0,
    "errors": 0,
    "seconds": 393.19,
    "exit_code": 0,
    "log": "data/reports/round23/full_regression.log",
    "junit": "data/reports/round23/full_regression.junit.xml",
    "note": "round22 的 2008 + 本轮新增 3 条事件测试",
}
measured["synthetic_task_chain"] = {
    "environment": "synthetic",
    "daily": "11/11（45.15s）",
    "main_story": "5/5（14.02s）",
    "chest": "3/3（58.74s）",
    "farming": "3/3（103.27s）",
    "passed": 4,
    "unmet_total": 0,
}
STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print("state updated")
