"""round16：把全量回归结果回填到状态文件。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT / "data" / "reports" / "round16" / "round16_state.json"


def main() -> int:
    data = json.loads(STATE.read_text(encoding="utf-8"))
    data["measured_results"]["full_regression"] = {
        "tests": 1991,
        "passed": 1983,
        "skipped": 8,
        "failed": 0,
        "errors": 0,
        "seconds": 353.8,
        "exit_code": 0,
        "log": "data/reports/round16/full_regression.log",
        "junit": "data/reports/round16/full_regression.junit.xml",
        "note": "round15 的 1987 + 本轮新增 4 条标题锚点测试",
    }
    STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print("state updated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())