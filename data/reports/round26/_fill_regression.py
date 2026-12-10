"""round26：回填全量回归结果。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT / "data/reports/round26/round26_state.json"

data = json.loads(STATE.read_text(encoding="utf-8"))
data["measured_results"]["full_regression"] = {
    "tests": 2013,
    "passed": 2005,
    "skipped": 8,
    "failed": 0,
    "errors": 0,
    "seconds": 478.52,
    "exit_code": 0,
    "log": "data/reports/round26/full_regression.log",
    "junit": "data/reports/round26/full_regression.junit.xml",
    "note": "与 round25 同为 2013 条（本轮改的是计数归属，测试数量不变）",
}
STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print("state updated")
