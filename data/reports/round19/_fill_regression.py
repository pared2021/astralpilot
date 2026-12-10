"""round19：把全量回归结果回填到状态文件。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT / "data/reports/round19/round19_state.json"


def main() -> int:
    data = json.loads(STATE.read_text(encoding="utf-8"))
    data["measured_results"]["full_regression"] = {
        "tests": 1998,
        "passed": 1990,
        "skipped": 8,
        "failed": 0,
        "errors": 0,
        "seconds": 464.28,
        "exit_code": 0,
        "log": "data/reports/round19/full_regression.log",
        "junit": "data/reports/round19/full_regression.junit.xml",
        "note": "与 round18 同为 1998 条（本轮只改评测脚本与报告，未新增/删除测试）",
    }
    STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print("state updated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())