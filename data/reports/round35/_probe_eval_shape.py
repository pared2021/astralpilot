#!/usr/bin/env python3
import json, collections
from pathlib import Path
ROOT = Path(r"D:\xiix")
d = json.loads((ROOT / "data/reports/round34/eval_weak_206_after_reject_nn_only.json").read_text(encoding="utf-8"))
print("top-level keys:", list(d.keys())[:20])
def walk(o, depth=0):
    if depth > 2: return
    if isinstance(o, dict):
        for k, v in list(o.items())[:12]:
            print("  " * depth, k, type(v).__name__, (len(v) if isinstance(v, (list, dict)) else v) if not isinstance(v, str) else v[:60])
            if isinstance(v, (dict, list)) and depth < 2:
                walk(v, depth + 1)
walk(d)
