#!/usr/bin/env python3
import json
from pathlib import Path
ROOT = Path(r"D:\xiix")
d = json.loads((ROOT / "data/reports/round34/eval_weak_206_after_reject_nn_only.json").read_text(encoding="utf-8"))
want = ("frame_12_world_initial.png", "m2_01_confirm.png")
for f in d["frames"]:
    if str(f.get("path","")).endswith(want):
        print("=" * 100)
        print(json.dumps({k: f.get(k) for k in
            ("path","label","screen_id","primary","known","confidence","reason","sources","candidates",
             "templates","ocr","nn","elapsed_ms")}, ensure_ascii=False, indent=2)[:4000])
