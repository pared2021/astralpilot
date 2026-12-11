import json
from pathlib import Path
ROOT = Path(r"D:/xiix")
ocr = json.loads((ROOT/"data/reports/round32/eval_weak_206_after_confirm.json").read_text(encoding="utf-8"))
fast = json.loads((ROOT/"data/reports/round32/_probe_weak_fast_path_r32.json").read_text(encoding="utf-8"))
fast_by_name = {}
for r in fast["frames"]:
    fast_by_name[r["name"]] = r

print("sample nn field:", json.dumps(ocr["frames"][0].get("nn"), ensure_ascii=False)[:300])
print("sample templates field:", json.dumps(ocr["frames"][0].get("templates"), ensure_ascii=False)[:200])
print()
rows = []
for f in ocr["frames"]:
    name = Path(f["path"]).name
    tpl_hits = len(f.get("templates") or [])
    s = f.get("sources") or {}
    nnv = float(s.get("nn") or 0)
    ocr_ev = float(s.get("ocr") or 0) or bool(s.get("ocr_semantic"))
    tpl_ev = float(s.get("template") or 0)
    nnf = f.get("nn") or {}
    rows.append({
        "name": name, "label": f.get("label"), "pred_ocr": f.get("screen_id"),
        "known_ocr": f.get("known"), "tpl_hits": tpl_hits, "tpl_ev": tpl_ev,
        "ocr_ev": ocr_ev, "nn": nnv, "nn_label": nnf.get("label") or nnf.get("top_label"),
        "nn_p": nnf.get("probability") or nnf.get("p") or nnf.get("confidence"),
        "fast_pred": fast_by_name.get(name, {}).get("screen_id"),
        "fast_known": fast_by_name.get(name, {}).get("known"),
    })
# 零外部证据帧：没有任何模板命中，且 OCR 路径下也没有 OCR 证据
zero = [r for r in rows if r["tpl_hits"] == 0 and not r["ocr_ev"]]
print("零外部证据帧（无模板命中 + 无OCR证据）:", len(zero))
for r in zero:
    print("  label=%-12s ocr_pred=%-10s fast_pred=%-10s fast_known=%-5s nn=%.3f nn_label=%s" % (
        r["label"], r["pred_ocr"], r["fast_pred"], r["fast_known"], r["nn"], r["nn_label"]))
print()
print("fast path by_label:", json.dumps(fast["by_label"], ensure_ascii=False, indent=1)[:2000])
