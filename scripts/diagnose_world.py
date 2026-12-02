"""世界族界面（world / interact_prompt / battle）识别诊断。

背景：修好「main_menu 上按 ESC」的死循环后，三个任务第一次真正走进大世界，
识别准确率随即从 97~100% 掉到 9.6~15%（daily 有 188 帧被判成 battle）。
之前的高准确率是**假象**——机器人根本没到过 world，只在 main_menu/phone_menu 打转。

本脚本把「认一认」从行为循环里剥出来单测：给定一个界面真值，看模板证据、OCR、
候选集大小与最终判定，定位是哪一路证据把界面判错。

运行：
    python scripts/diagnose_world.py                       # 默认 world/interact_prompt/battle
    python scripts/diagnose_world.py --screens world,map   # 指定界面
    python scripts/diagnose_world.py --hint                # 模拟引擎的邻域收窄候选集
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

from astralpilot.core.config import Config  # noqa: E402
from astralpilot.runtime.bootstrap import build_stack  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--screens", default="world,interact_prompt,battle,battle_victory,main_menu,map")
    ap.add_argument("--scenario", default="sandbox")
    ap.add_argument("--hint", action="store_true", help="用上一界面做邻域收窄（复现引擎行为）")
    ap.add_argument("--top", type=int, default=8)
    a = ap.parse_args()

    from mockgame.env import MockHSREnv

    env = MockHSREnv(seed=0, scenario=a.scenario)
    env.reset()
    cfg = Config.load()
    stack = build_stack(env=env, overrides={
        "capture.backend": "synthetic", "action.backend": "mock",
        "capture.fps_limit": 0, "engine.tick_interval": 0.0,
        "perception.nn.enabled": False, "perception.ocr.enabled": True,
        "learning.enabled": False,
    })
    engine = stack["engine"]
    graph = stack["graph"]
    prev: list[str] = []
    bad = 0
    for sid in [s.strip() for s in a.screens.split(",") if s.strip()]:
        env.force_screen(sid)
        frame = engine.producer.next()
        raw = (frame.meta or {}).get("truth") or {}
        truth = raw.get("screen_id", sid) if isinstance(raw, dict) else str(raw)
        labels = list((raw.get("labels") or {})) if isinstance(raw, dict) else []
        hint = prev if a.hint else None
        perc = engine.perception.perceive(frame, hint=hint)
        est = engine.estimator.estimate(perc, hint=hint)
        if est.is_unknown or est.confidence < float(cfg.get("engine.recheck_confidence", 0.55)):
            perc = engine.perception.perceive(frame, hint=hint, need_ocr=True, ocr_regions=None)
            est = engine.estimator.estimate(perc, hint=hint)
        engine.perception.set_prev_unknown(est.is_unknown)
        ids = graph.candidate_templates(hint, expand=engine.perception.cfg.neighbor_expand) if hint \
            else graph.candidate_templates([], expand=0)
        hits = sorted(perc.templates, key=lambda h: -h.score)[:a.top]
        ok = est.screen_id == truth or (labels and set(labels) == {est.screen_id, *(o for o, _ in est.overlays)})
        bad += int(not ok)
        print(f"\n=== 真值={truth}  判定={est.screen_id} conf={est.confidence:.3f} "
              f"{'OK' if ok else '✗ 误判'}  叠加层={est.overlays}  候选模板={len(ids)}")
        print("    模板证据:", ", ".join(f"{h.template_id.split('/',1)[-1]}={h.score:.3f}" for h in hits))
        print("    候选排名:", ", ".join(f"{k}={v:.3f}" for k, v in list(est.candidates)[:6]))
        print("    胜出理由:", est.reason, "| 分路=", {k: round(v, 3) for k, v in est.sources.items()
                                                      if not isinstance(v, list)})
        for k, v in (est.sources or {}).items():
            if isinstance(v, list) and v and isinstance(v[0], (list, tuple)):
                print(f"    {k}:", ", ".join(f"{kk}={vv:.3f}" for kk, vv in list(v)[:6]))
        if perc.texts:
            print("    OCR:", ", ".join(f"「{t.text}」" for t in perc.texts[:8]))
        prev = [est.screen_id]
    print(f"\n汇总：{bad} 个界面误判（共 {len(a.screens.split(','))} 个）")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
