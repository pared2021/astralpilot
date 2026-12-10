"""D2 测量：宝箱/锄大地没跑完，是"步数预算不够"还是"任务逻辑缺陷"？

方法：同一合成环境、同一任务，只改步数预算（150 -> 400 -> 800），看后置条件是否随预算达成。
判读：
- 预算加大后达成 -> 是预算/探索效率问题（可工程解决）；
- 预算加大后仍不达成 -> 是任务逻辑或环境能力问题（要改任务实现或补语料）。
只读：合成环境 + mock 控制器，不连游戏、不发真实输入。
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from astralpilot.gui.task_dryrun import run_task_dryrun  # noqa: E402

OUT = ROOT / "data/reports/round08/budget_probe_results.json"


def main() -> int:
    rows = []
    for task_id in ("chest", "farming"):
        for budget in (150, 400, 800):
            started = time.perf_counter()
            try:
                result = run_task_dryrun(task_id, max_steps=budget)
            except Exception as exc:  # noqa: BLE001
                result = {"verdict": "未通过", "verdict_ok": False,
                          "error": f"{type(exc).__name__}: {exc}", "conditions": [], "unmet": []}
            result["max_steps"] = budget
            result["wall_seconds"] = round(time.perf_counter() - started, 2)
            rows.append(result)
            print(f"[{result['verdict']}] {task_id} budget={budget} "
                  f"steps={result.get('steps_done')} {result.get('wall_seconds')}s "
                  f"unmet={result.get('unmet')}", flush=True)
    payload = {
        "schema_version": 1,
        "mode": "task_dryrun_budget_probe",
        "environment": "synthetic",
        "real_input": False,
        "rows": rows,
        "conclusion": {
            task_id: {
                "pass_at_budgets": [r["max_steps"] for r in rows if r["task_id"] == task_id and r.get("verdict_ok")],
                "verdict": ("预算问题：加大步数预算后达成" if any(r.get("verdict_ok") for r in rows if r["task_id"] == task_id)
                            else "逻辑/环境问题：预算加到 800 仍未达成"),
            }
            for task_id in ("chest", "farming")
        },
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload["conclusion"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
