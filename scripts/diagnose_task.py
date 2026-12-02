"""任务级逐帧诊断：在 e2e 相同的装配下跑单个任务，每一步记录环境真值。

与 run_e2e 的区别：run_e2e 只看最终目标达成；本脚本把"机器人在哪、看见什么、
为什么这么决定"逐步落盘，用于定位 chest 9/10、daily 3/4 这类"差一点"的根因。

真值（玩家坐标/剩余宝箱/活动计数）仅用于诊断输出，决策层读不到。

用法:
    python scripts/diagnose_task.py --task chest
    python scripts/diagnose_task.py --task daily
    python scripts/diagnose_task.py --task chest --tail 60   # 只看末尾 60 步
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

from astralpilot.core.config import Config  # noqa: E402,F401
from astralpilot.runtime.bootstrap import build_stack  # noqa: E402
from astralpilot.tasks import build_task  # noqa: E402

SCENARIOS = {"daily": "daily", "main_story": "main_story", "chest": "chest", "farming": "farming"}


def _env_snapshot(env: Any, task_id: str) -> str:
    """环境真值一行摘要（诊断专用）。"""
    w = getattr(env, "world", None)
    p = env.progress
    if w is None:
        return ""
    parts = [f"pos=({w.px:.0f},{w.py:.0f}) hdg={w.heading:.0f}°"]
    if task_id == "chest":
        un = [c for c in w.chests if not c.opened]
        near = min((math.hypot(c.x - w.px, c.y - w.py) for c in un), default=None)
        vis = sum(1 for c in un if math.hypot(c.x - w.px, c.y - w.py) <= 30.0)
        parts.append(f"chests={p.get('chests_opened',0)}/{len(w.chests)} 未开={len(un)} "
                     f"30m内={vis} 最近={near:.1f}m" if near is not None
                     else f"chests={p.get('chests_opened',0)}/{len(w.chests)} 未开=0")
        if near is not None and near <= 30.0:
            c = min(un, key=lambda c: math.hypot(c.x - w.px, c.y - w.py))
            bear = (math.degrees(math.atan2(c.x - w.px, -(c.y - w.py))) - w.heading + 180) % 360 - 180
            parts.append(f"最近宝箱 {c.id} 方位{bear:+.0f}°")
    if task_id == "daily":
        parts.append(f"活动[杀{p.get('enemies_killed',0)} 箱{p.get('chests_opened',0)} "
                     f"采{p.get('harvests_taken',0)}] 点={p.get('daily_training_points',0)} "
                     f"领={p.get('daily_reward_claimed',False)}")
    if task_id == "farming":
        parts.append(f"杀{p.get('enemies_killed',0)} 采{p.get('harvests_taken',0)} "
                     f"箱{p.get('chests_opened',0)}")
    return " ".join(parts)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", default="chest")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--max-steps", type=int, default=600)
    ap.add_argument("--out", default="data/_task_trace.log")
    ap.add_argument("--tail", type=int, default=0, help="只打印末尾 N 步（文件仍写全量）")
    a = ap.parse_args()

    from mockgame.env import MockHSREnv

    env = MockHSREnv(seed=a.seed, width=1920, height=1080, scenario=SCENARIOS.get(a.task, a.task))
    env.reset()
    overrides = {
        "capture.backend": "synthetic", "action.backend": "mock",
        "capture.fps_limit": 0, "engine.tick_interval": 0.0,
        "engine.max_steps_per_task": a.max_steps, "engine.max_steps_per_subgoal": a.max_steps,
        "perception.nn.enabled": False, "perception.ocr.enabled": True,
        "learning.db_path": "data/_diag_experience.db", "learning.enabled": False,
        "safety.max_runtime_hours": 24.0,
    }
    stack = build_stack(env=env, overrides=overrides)
    engine = stack["engine"]
    task = build_task(a.task, stack["cfg"], store=stack["store"], navigator=stack["navigator"])

    lines: list[str] = []
    orig_step = engine.step
    nav = stack["navigator"]
    w0 = env.world
    spawn = (w0.px, w0.py)

    def step_hook(tsk: Any, ctx: Any, sub: Any) -> Any:
        i = engine.state.steps
        rec = orig_step(tsk, ctx, sub)
        truth = getattr(rec, "truth", None) or {}
        tscr = truth.get("screen_id", "") if isinstance(truth, dict) else ""
        env_line = _env_snapshot(env, a.task)
        ctx_keys = {k: v for k, v in ctx.progress.items()
                    if k in ("warps_done", "chests_opened", "enemies_killed", "harvests_taken",
                             "daily_points") and not k.startswith("_")}
        # 里程计（相对出生点）vs 真值：定位探索失效是"规划问题"还是"定位漂移"
        odo = ""
        if nav is not None and hasattr(nav, "_odo"):
            ox, oy, oh = nav._odo
            ex, ey = env.world.px - spawn[0], env.world.py - spawn[1]
            herr = ((oh - env.world.heading + 180) % 360) - 180
            odo = (f"odo=({ox:.0f},{oy:.0f},{oh:.0f}°) err=({ox - ex:+.0f},{oy - ey:+.0f},{herr:+.0f}°) "
                   f"cov={len(nav._visited)} blk={len(nav._blocked)} tgt={nav._frontier_target}")
        line = (f"#{i:<4} sub={getattr(sub, 'name', '-'):<10} est={rec.screen_id:<16} "
                f"truth={tscr:<16} r={rec.reward:+.2f} act={rec.action.describe()[:46]:<46} "
                f"| {env_line} | {odo} | ctx={ctx_keys} | {rec.action.reason[:50] or rec.reason[:50]}")
        lines.append(line)
        return rec

    engine.step = step_hook  # type: ignore[method-assign]
    t0 = time.time()
    prog = engine.run_task(task, max_steps=a.max_steps)
    wall = time.time() - t0

    out = ROOT / a.out
    out.parent.mkdir(parents=True, exist_ok=True)
    header = (f"task={a.task} seed={a.seed} steps={len(lines)} wall={wall:.1f}s "
              f"status={prog.status.value} msg={prog.message}\n"
              f"env_progress={ {k: v for k, v in env.progress.items() if isinstance(v, (int, float, bool))} }\n")
    if nav is not None and hasattr(nav, "_cell"):
        rows = []
        for c in env.world.chests:
            if c.opened:
                continue
            # 宝箱在"真实相对坐标"下所在格 vs 里程计覆盖集：在集合里 = 假覆盖（定位/标记问题）
            rel = (c.x - spawn[0], c.y - spawn[1])
            cell = nav._cell(*rel)
            rows.append(f"{c.id}@rel({rel[0]:+.0f},{rel[1]:+.0f}) cell={cell} "
                        f"{'已标覆盖(假覆盖!)' if cell in nav._visited else '未覆盖'}"
                        f"{' blocked' if cell in nav._blocked else ''}")
        header += "unopened=" + "; ".join(rows) + "\n"
        header += f"odometry={nav.odo_report()} calib={nav.calib.report()}\n"
    with open(out, "w", encoding="utf-8") as f:
        f.write(header + "\n".join(lines) + "\n")
    show = lines[-a.tail:] if a.tail else lines
    print(header)
    for ln in show:
        print(ln)
    print(f"\n[写入] {out}  (共 {len(lines)} 步)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
