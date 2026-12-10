"""round25：回填全量回归结果。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT / "data/reports/round25/round25_state.json"

data = json.loads(STATE.read_text(encoding="utf-8"))
data["measured_results"]["full_regression"] = {
    "tests": 2013,
    "passed": 2005,
    "skipped": 8,
    "failed": 0,
    "errors": 0,
    "seconds": 392.99,
    "exit_code": 0,
    "log": "data/reports/round25/full_regression.log",
    "junit": "data/reports/round25/full_regression.junit.xml",
    "note": "round24 的 2012 + 本轮新增 1 条工作台首页测试",
}
STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print("state updated")
