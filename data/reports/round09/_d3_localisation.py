"""D3 探针：锄大地到底差在哪——任务计数 vs 环境真值 vs 世界里还剩什么。

对比三个数：
1. 任务自报 kills（self._kills_seen，可能是"打了 N 场"而不是"打死了 N 个敌人"）；
2. 环境真值 enemies_killed（合成环境里真正死掉的敌人个数）；
3. 世界里还活着的敌人（alive=True）。
差在哪一层，结论就落在哪一层。
只读：合成环境 + mock 控制器。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from astralpilot.core.config import Config  # noqa: E402
from astralpilot.runtime.bootstrap import build_stack  # noqa: E402
from astralpilot.tasks.farming import FarmingTask  # noqa: E402
from mockgame.env import MockHSREnv  # noqa: E402


def run(scenario: str, task_id: str, max_steps: int, seed: int = 0) -> dict:
    env = MockHSREnv(seed=seed, scenario=scenario)
    env.reset()
    stack = build_stack(env=env)
    engine = stack["engine"]
    options = dict(Config.load().section(f"tasks.{task_id}"))
    if task_id == "farming":
        task = FarmingTask(options=options, store=stack["store"], navigator=stack["navigator"])
    else:
        from astralpilot.tasks.chest import ChestTask

        task = ChestTask(options=options, store=stack["store"], navigator=stack["navigator"])
    progress = engine.run_task(task, max_steps=max_steps)
    world = getattr(env, "_world", None)
    enemies = []
    harvests = []
    chests = []
    if world is not None:
        enemies = [{"id": e.id, "alive": bool(getattr(e, "alive", True)),
                    "x": round(float(getattr(e, "x", 0.0)), 1),
                    "y": round(float(getattr(e, "y", 0.0)), 1)} for e in getattr(world, "enemies", [])]
        harvests = [{"id": h.id, "taken": bool(getattr(h, "taken", not getattr(h, "alive", True))),
                     "x": round(float(getattr(h, "x", 0.0)), 1),
                     "y": round(float(getattr(h, "y", 0.0)), 1)} for h in getattr(world, "harvests", [])]
        chests = [{"id": c.id, "opened": bool(getattr(c, "opened", False)),
                   "x": round(float(getattr(c, "x", 0.0)), 1),
                   "y": round(float(getattr(c, "y", 0.0)), 1)} for c in getattr(world, "chests", [])]
    truth = dict(getattr(env, "_progress", {}) or {})
    metrics = dict(progress.metrics or {})
    return {
        "scenario": scenario,
        "task_id": task_id,
        "max_steps": max_steps,
        "status": str(getattr(progress.status, "value", progress.status)),
        "message": str(progress.message or ""),
        "task_reported": {
            "kills": metrics.get("kills"),
            "harvests": metrics.get("harvests"),
            "chests": metrics.get("chests"),
            "battles": metrics.get("battles"),
            "chests_opened": metrics.get("chests_opened"),
            "chests_total": metrics.get("chests_total"),
        },
        "env_truth": {
            "enemies_killed": truth.get("enemies_killed"),
            "harvests_taken": truth.get("harvests_taken"),
            "chests_opened": truth.get("chests_opened"),
            "chests_total": truth.get("chests_total"),
        },
        "world_remaining": {
            "enemies_alive": [e for e in enemies if e["alive"]],
            "enemies_total": len(enemies),
            "harvests_not_taken": [h for h in harvests if not h["taken"]],
            "harvests_total": len(harvests),
            "chests_not_opened": [c for c in chests if not c["opened"]],
            "chests_total": len(chests),
        },
    }


def main() -> int:
    out = {
        "schema_version": 1,
        "mode": "task_d3_localisation",
        "environment": "synthetic",
        "real_input": False,
        "cases": [
            run("farming", "farming", 400),
            run("chest", "chest", 400),
        ],
    }
    target = Path(__file__).with_name("d3_localisation_results.json")
    target.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
