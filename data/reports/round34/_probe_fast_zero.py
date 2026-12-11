import json
from pathlib import Path
ROOT = Path(r"D:/xiix")
ocr = json.loads((ROOT/"data/reports/round32/eval_weak_206_after_confirm.json").read_text(encoding="utf-8"))
fast = json.loads((ROOT/"data/reports/round32/_probe_weak_fast_path_r32.json").read_text(encoding="utf-8"))
fast_by_name = {r["name"]: r for r in fast["frames"]}

zero_tpl = []
for f in ocr["frames"]:
    hits = f.get("templates") or []
    if len(hits) == 0:
        name = Path(f["path"]).name
        fr = fast_by_name.get(name, {})
        s = f.get("sources") or {}
        zero_tpl.append({
            "label": f["label"], "ocr_pred": f["screen_id"], "ocr_known": f["known"],
            "ocr_tpl": s.get("template"), "ocr_ocr": s.get("ocr"),
            "fast_pred": fr.get("screen_id"), "fast_known": fr.get("known"),
            "fast_correct": fr.get("screen_id") == f["label"],
        })
print("无任何模板命中的帧:", len(zero_tpl))
correct = [z for z in zero_tpl if z["fast_correct"]]
print("其中快路径判对的:", len(correct))
for z in zero_tpl:
    print("  label=%-12s ocr_pred=%-10s fast_pred=%-10s fast_correct=%s ocr_tpl=%s ocr_ocr=%s" % (
        z["label"], z["ocr_pred"], z["fast_pred"], z["fast_correct"], z["ocr_tpl"], z["ocr_ocr"]))
print()
# 快路径判对的 163 帧里，有多少是靠模板命中
correct_fast = [r for r in fast["frames"] if r["screen_id"] == r["label"]]
print("快路径判对:", len(correct_fast))
with_tpl = 0
for f in ocr["frames"]:
    name = Path(f["path"]).name
    fr = fast_by_name.get(name)
    if fr and fr["screen_id"] == fr["label"] and len(f.get("templates") or []) > 0:
        with_tpl += 1
print("  其中在 OCR 路径里模板有命中:", with_tpl, "-> 无模板命中却判对:", len(correct_fast) - with_tpl)
