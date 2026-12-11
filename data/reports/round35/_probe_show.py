#!/usr/bin/env python3
import json
from pathlib import Path
ROOT = Path(r"D:\xiix")
d = json.loads((ROOT / "data/reports/round35/_probe_m2_after.json").read_text(encoding="utf-8"))
f = d["frames"][0]
print(json.dumps({k: f.get(k) for k in
    ("label","screen_id","primary","known","confidence","reason","sources","candidates","templates","elapsed_ms")},
    ensure_ascii=False, indent=2))
