#!/usr/bin/env python3
import json
from pathlib import Path
ROOT = Path(r"D:\xiix")
d = json.loads((ROOT / "data/reports/round34/eval_weak_206_after_reject_nn_only.json").read_text(encoding="utf-8"))
frames = d["frames"]
print("frame keys:", list(frames[0].keys()))
bad = []
for f in frames:
    label = f.get("label")
    pred = f.get("screen_id") or f.get("predicted") or f.get("prediction")
    if pred != label:
        bad.append(f)
print("MISMATCH", len(bad))
for f in bad:
    print(json.dumps({k: f.get(k) for k in
        ("name", "path", "label", "screen_id", "predicted", "known", "confidence", "reason", "wall_ms")
        if k in f}, ensure_ascii=False))
print()
print("---- sample frame ----")
print(json.dumps(frames[0], ensure_ascii=False)[:1200])
