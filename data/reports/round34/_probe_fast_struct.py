import json
from pathlib import Path
ROOT = Path(r"D:/xiix")

def load(p): return json.loads((ROOT/p).read_text(encoding="utf-8"))

ocr = load("data/reports/round32/eval_weak_206_after_confirm.json")
fast = load("data/reports/round32/_probe_weak_fast_path_r32.json")
print("fast keys:", list(fast.keys())[:20])
ff = fast.get("frames") or fast.get("results") or []
if not ff:
    for k, v in fast.items():
        if isinstance(v, list) and v and isinstance(v[0], dict):
            print("list field:", k, len(v), list(v[0].keys())[:20]); ff = v; break
print("fast frames:", len(ff))
if ff:
    print("sample:", json.dumps(ff[0], ensure_ascii=False)[:800])
