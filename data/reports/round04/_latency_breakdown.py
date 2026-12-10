"""延迟归因：逐帧耗时 + 感知各路耗时（模板/OCR/NN），判断 200ms 预算被谁吃掉。"""
from __future__ import annotations

import json
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[3]

for split, filename in (("clean", "eval_clean.json"), ("full", "eval_full.json")):
    report = json.loads((ROOT / "data/reports/round04" / filename).read_text(encoding="utf-8"))
    rows = []
    for frame in report["frames"]:
        elapsed = frame.get("elapsed_ms") or {}
        rows.append({
            "seq": frame.get("seq"),
            "label": frame.get("label"),
            "screen_id": frame.get("screen_id"),
            "wall_ms": frame.get("wall_ms"),
            "template_ms": elapsed.get("template"),
            "ocr_ms": elapsed.get("ocr"),
            "nn_ms": elapsed.get("nn"),
        })
    print(f"=== {split} ({len(rows)} frames) ===")
    for row in rows:
        print(f"  seq={row['seq']:>2} {str(row['label']):<16} -> {str(row['screen_id']):<16} "
              f"wall={row['wall_ms']:>8.1f}ms tpl={row['template_ms']} ocr={row['ocr_ms']} nn={row['nn_ms']}")
    ocr_vals = [r["ocr_ms"] for r in rows if isinstance(r["ocr_ms"], (int, float))]
    tpl_vals = [r["template_ms"] for r in rows if isinstance(r["template_ms"], (int, float))]
    nn_vals = [r["nn_ms"] for r in rows if isinstance(r["nn_ms"], (int, float))]
    walls = [float(r["wall_ms"]) for r in rows]
    warm = walls[3:] if len(walls) > 4 else walls
    print(f"  wall: all mean={mean(walls):.1f}ms  warm(first3 excluded) mean={mean(warm):.1f}ms")
    for name, vals in (("template", tpl_vals), ("ocr", ocr_vals), ("nn", nn_vals)):
        if vals:
            print(f"  {name}: n={len(vals)} mean={mean(vals):.1f}ms max={max(vals):.1f}ms")
