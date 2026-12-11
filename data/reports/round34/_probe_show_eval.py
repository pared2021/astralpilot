import json
from pathlib import Path
ROOT = Path(r"D:/xiix")
d = json.loads((ROOT/"data/reports/round34/_probe_mini_eval.json").read_text(encoding="utf-8"))
print("top keys:", list(d.keys()))
for k in ("counts","by_label","policy","summary"):
    if k in d: print(k, "=", json.dumps(d[k], ensure_ascii=False)[:600])
# find the per-frame record with full detail
def walk(o, path=""):
    if isinstance(o, dict):
        for k, v in o.items():
            walk(v, path + "/" + k)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            walk(v, path + "[%d]" % i)
print()
print("=== full frame record ===")
fr = d.get("frames") or []
print(json.dumps(fr, ensure_ascii=False, indent=1)[:3000])
for key in ("ocr","per_frame","details","samples"):
    if key in d:
        print("=== ", key, " ===")
        print(json.dumps(d[key], ensure_ascii=False, indent=1)[:2500])
