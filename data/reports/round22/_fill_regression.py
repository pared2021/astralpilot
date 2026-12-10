"""round22：回填全量回归与合成任务链结果。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT / "data/reports/round22/round22_state.json"

data = json.loads(STATE.read_text(encoding="utf-8"))
measured = data["measured_results"]
measured["full_regression"] = {
    "tests": 2008,
    "passed": 2000,
    "skipped": 8,
    "failed": 0,
    "errors": 0,
    "seconds": 397.74,
    "exit_code": 0,
    "log": "data/reports/round22/full_regression.log",
    "junit": "data/reports/round22/full_regression.junit.xml",
    "note": "round21 的 2005 + 本轮新增 3 条可见性测试",
}
measured["synthetic_task_chain"] = {
    "environment": "synthetic",
    "daily": "11/11（76.91s）",
    "main_story": "5/5（15.63s）",
    "chest": "3/3（54.80s）",
    "farming": "3/3（73.06s）",
    "passed": 4,
    "unmet_total": 0,
    "note": "与回归并发运行，耗时比 round21 略高（CPU 争用），判定不受影响",
}
STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print("state updated")
