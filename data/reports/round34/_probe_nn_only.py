import json
from collections import Counter
from pathlib import Path
ROOT = Path(r"D:/xiix")
d = json.loads((ROOT/"data/reports/round32/eval_weak_206_after_confirm.json").read_text(encoding="utf-8"))
fr = d["frames"]
print("frames:", len(fr))
print("summary:", json.dumps(d["summary"], ensure_ascii=False)[:400])
nn_only = []
for f in fr:
    s = f.get("sources") or {}
    tpl = float(s.get("template") or 0); ocr = float(s.get("ocr") or 0)
    sem = bool(s.get("ocr_semantic"))
    if tpl <= 0.01 and ocr <= 0.01 and not sem:
        nn_only.append(f)
print("NN-only accepted frames (template==0, ocr==0):", len(nn_only))
c = Counter()
for f in nn_only:
    c[(f.get("screen_id"), f.get("known"), f.get("top1_correct"))] += 1
for k, v in sorted(c.items(), key=lambda kv: -kv[1]):
    print("   ", k, v)
print()
print("NN-only frame details:")
for f in nn_only:
    print("  label=%-14s pred=%-10s conf=%.3f known=%s correct=%s reason=%s" % (
        f.get("label"), f.get("screen_id"), f.get("confidence") or 0, f.get("known"), f.get("top1_correct"), (f.get("reason") or "")[:40]))
print()
err = [f for f in fr if not f.get("top1_correct")]
print("TOTAL ERRORS:", len(err))
for f in err:
    print("   label=%-14s pred=%-10s conf=%.3f tpl=%s ocr=%s known=%s" % (
        f.get("label"), f.get("screen_id"), f.get("confidence") or 0,
        (f.get("sources") or {}).get("template"), (f.get("sources") or {}).get("ocr"), f.get("known")))
