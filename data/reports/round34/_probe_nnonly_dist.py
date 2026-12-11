import json
from pathlib import Path
ROOT = Path(r"D:/xiix")

ocr = json.loads((ROOT/"data/reports/round32/eval_weak_206_after_confirm.json").read_text(encoding="utf-8"))
fast = json.loads((ROOT/"data/reports/round32/_probe_weak_fast_path_r32.json").read_text(encoding="utf-8"))

print("=== OCR PATH (206) ===")
rows = []
for f in ocr["frames"]:
    s = f.get("sources") or {}
    tpl = float(s.get("template") or 0); ocrv = float(s.get("ocr") or 0)
    sem = bool(s.get("ocr_semantic")); nnv = float(s.get("nn") or 0)
    nn_only = tpl <= 0.01 and ocrv <= 0.01 and not sem
    rows.append((f.get("label"), f.get("screen_id"), f.get("known"), nn_only, nnv, f.get("confidence"), (f.get("reason") or "")[:36]))
nn_only_rows = [r for r in rows if r[3]]
print("NN-only count:", len(nn_only_rows))
for r in nn_only_rows:
    print("   label=%-12s pred=%-10s known=%-5s nn=%.3f conf=%s reason=%s" % (r[0], r[1], r[2], r[4], r[5], r[6]))
correct = sum(1 for r in rows if r[0] == r[1])
print("top1 correct:", correct, "/", len(rows))

print()
print("=== FAST PATH (206, no OCR) ===")
frows = []
for f in fast["frames"]:
    ts = f.get("template_scores") or {}
    tpl_hit = any(float(v) > 0.01 for v in ts.values())
    frows.append((f.get("label"), f.get("screen_id"), f.get("known"), (not tpl_hit), f.get("confidence"), len(ts)))
fonly = [r for r in frows if r[3]]
print("no-template count:", len(fonly))
fc = sum(1 for r in frows if r[0] == r[1])
print("top1 correct:", fc, "/", len(frows))
cc = {}
for r in frows:
    cc[(r[0], r[1])] = cc.get((r[0], r[1]), 0) + 1
print("fast-path confusion (label->pred):")
for k, v in sorted(cc.items(), key=lambda kv: (kv[0][0], kv[0][1])):
    if k[0] != k[1]:
        print("   %-14s -> %-14s %d" % (k[0], k[1], v))
