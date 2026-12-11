import json
from pathlib import Path
ROOT = Path(r"D:/xiix")
src = ROOT/"data/reports/round17/manifest_weak_186.json"
d = json.loads(src.read_text(encoding="utf-8"))
print("top keys:", list(d.keys()))
items = d.get("frames") or d.get("items") or d.get("samples")
print("n items:", len(items))
print("first item:", json.dumps(items[0], ensure_ascii=False)[:400])
tgt = [i for i in items if "frame_34_after_elevated_f" in str(i.get("path"))]
print("target items:", json.dumps(tgt, ensure_ascii=False, indent=1))
labels = {}
for i in items:
    labels[i.get("label")] = labels.get(i.get("label"), 0) + 1
print("label distribution:", json.dumps(labels, ensure_ascii=False, indent=1))
mini = dict(d)
mini["frames"] = tgt
mini["items"] = tgt
out = ROOT/"data/reports/round34/_probe_mini_manifest.json"
out.write_text(json.dumps(mini, ensure_ascii=False, indent=1), encoding="utf-8")
print("wrote", out)
