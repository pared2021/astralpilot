#!/usr/bin/env python3
"""A/B 诊断：G38 的「已知」闸门是不是合成任务链卡顿（GameStuckError）的原因。

同一份合成任务、同一个 mock 控制器，只切换 min_known_confidence：
  A: 0.45（当前出货口径，闸门生效）
  B: 0.0（闸门关闭，等价于 round34 行为）
对比：步数 / 卡死次数 / 判定结果；同时打印闸门会拦下的那些判定（conf < 0.45）。
只读、合成环境，不连游戏、不发真实输入。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(r"D:\xiix")
sys.path.insert(0, str(ROOT))

from astralpilot.cognition import state as state_mod  # noqa: E402
from astralpilot.gui.task_dryrun import run_task_dryrun  # noqa: E402

ORIGINAL = state_mod.FusionConfig
LOW_CONF: list[dict] = []


def make_config(threshold: float):
    class _Config(ORIGINAL):
        def __init__(self, *args, **kwargs):
            kwargs.setdefault("min_known_confidence", threshold)
            super().__init__(*args, **kwargs)

    return _Config


def run(task_id: str, threshold: float) -> dict:
    LOW_CONF.clear()
    state_mod.FusionConfig = make_config(threshold)
    import astralpilot.runtime.bootstrap as bootstrap

    bootstrap.FusionConfig = state_mod.FusionConfig
    try:
        result = run_task_dryrun(task_id, max_steps=800)
    finally:
        state_mod.FusionConfig = ORIGINAL
        bootstrap.FusionConfig = ORIGINAL
    return result


def main() -> int:
    task = sys.argv[1] if len(sys.argv) > 1 else "chest"
    out: dict = {"task": task, "runs": []}
    for threshold in (0.45, 0.0):
        result = run(task, threshold)
        out["runs"].append({
            "min_known_confidence": threshold,
            "verdict": result.get("verdict"),
            "verdict_ok": bool(result.get("verdict_ok")),
            "message": result.get("message"),
            "unmet": result.get("unmet"),
            "wall_seconds": result.get("wall_seconds"),
            "steps": result.get("steps"),
            "error": result.get("error"),
        })
        print(json.dumps(out["runs"][-1], ensure_ascii=False), flush=True)
    dest = ROOT / "data/reports/round35/_probe_chest_ab.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("written", dest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
