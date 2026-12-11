#!/usr/bin/env python3
"""round35 副本：与 round09 的合成四类任务链同源，但结果写到 round35 目录。

原因：data/reports/round09/task_dryrun_results.json 是**继承状态文件**
（AGENTS.md 第 9 节：勿覆盖、勿删除、勿顺手提交），不能被本轮重写。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from astralpilot.gui.task_dryrun import TASK_CN_NAME, run_task_dryrun  # noqa: E402

OUT = ROOT / "data/reports/round35/task_dryrun_results.json"
MAX_STEPS = 800


def main() -> int:
    results = []
    for task_id in ("daily", "main_story", "chest", "farming"):
        started = time.perf_counter()
        try:
            result = run_task_dryrun(task_id, max_steps=MAX_STEPS)
        except Exception as exc:  # noqa: BLE001
            result = {
                "task_id": task_id, "task_name": TASK_CN_NAME.get(task_id, task_id),
                "environment": "synthetic", "real_input": False, "verdict": "未通过",
                "verdict_ok": False, "error": f"{type(exc).__name__}: {exc}",
                "conditions": [], "unmet": [],
            }
        result["wall_seconds"] = round(time.perf_counter() - started, 2)
        results.append(result)
        print(f"[{result['verdict']}] {task_id} | {result.get('message', '')} "
              f"| {result.get('wall_seconds')}s | unmet={result.get('unmet')}", flush=True)
    payload = {
        "schema_version": 1,
        "mode": "task_dryrun_batch_round35",
        "environment": "synthetic",
        "real_input": False,
        "max_steps": MAX_STEPS,
        "note": "合成环境（合成画面 + mock 控制器）：验证任务链逻辑与后置条件判定口径，不是真实游戏结果；"
                "本轮结果写到 round35 目录，round09 的继承状态文件未被改写。",
        "results": results,
        "summary": {
            "tasks": len(results),
            "passed": sum(1 for r in results if r.get("verdict_ok")),
            "unmet_total": sum(len(r.get("unmet") or []) for r in results),
        },
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload["summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
