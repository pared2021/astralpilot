"""round19：按钮召回的两种检测器口径对照。

  模板检测器（快路径）：裁真实按钮模板 + ROI 匹配  → round18 的 0.9184
  OCR 检测器（产品实际点击路径）：OCR 文本 + 位置   → 产品真正用来点按钮的那条路

产品里按钮动作走的是 OCR 语义边（text_btn_claim_all / text_btn_back …，requires_text），
所以"关键按钮召回"必须按**产品实际用的检测器**来算，模板口径只作快路径对照。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path("D:/xiix")
GT = json.loads((ROOT / "data/reports/round18/button_gt.json").read_text(encoding="utf-8"))
TITLES = json.loads((ROOT / "data/reports/round17/corpus_titles.json").read_text(encoding="utf-8"))
MAN = json.loads((ROOT / "data/reports/round17/manifest_weak_186.json").read_text(encoding="utf-8"))
label_by_path = {f["path"]: f["label"] for f in MAN["frames"]}

ocr_by_frame = {}
for row in TITLES:
    ocr_by_frame[str(ROOT / row["frame"])] = row["texts"]

TOL = 8
results = []
for entry in GT["buttons"]:
    rect = entry["rect"]
    hits = 0
    misses = []
    for path in entry["frame_paths"]:
        texts = ocr_by_frame.get(path)
        if texts is None:
            continue
        found = False
        for item in texts:
            if item["text"].strip() != entry["button_text"]:
                continue
            tx, ty, tw, th = item["rect"]
            if abs(tx - rect[0]) <= TOL and abs(ty - rect[1]) <= TOL:
                found = True
                break
        if found:
            hits += 1
        else:
            misses.append(path)
    results.append({
        "screen_id": entry["screen_id"],
        "button_text": entry["button_text"],
        "rect": rect,
        "gt_frames": len(entry["frame_paths"]),
        "ocr_hits": hits,
        "ocr_recall": round(hits / len(entry["frame_paths"]), 4) if entry["frame_paths"] else None,
        "misses": misses[:3],
    })

total = sum(r["gt_frames"] for r in results)
hit = sum(r["ocr_hits"] for r in results)
out = {
    "schema_version": 1,
    "mode": "button_recall_two_detectors",
    "protocol": {
        "ocr_detector": f"OCR 文本命中且像素位置漂移<={TOL}px（产品实际点击按钮用的就是 OCR 语义边）",
        "template_detector": "round18：真实按钮模板 + 运行时 ROI 匹配（阈值 0.9）",
        "ground_truth": "data/reports/round18/button_gt.json（derived 弱监督）",
    },
    "summary": {
        "buttons": len(results),
        "gt_button_instances": total,
        "ocr_hits": hit,
        "button_recall_ocr": round(hit / total, 4) if total else None,
        "button_recall_template": 0.9184,
        "note": "模板口径在同页同形/多状态按钮上会漏（纯像素）；OCR 口径按文字+位置，跨状态都算命中",
    },
    "buttons": results,
}
dest = ROOT / "data/reports/round19/button_recall_two_detectors.json"
dest.parent.mkdir(parents=True, exist_ok=True)
dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
for row in results:
    print("  {:<16} {:<8} ocr={}/{} template_note={}".format(
        row["screen_id"], row["button_text"], row["ocr_hits"], row["gt_frames"],
        "低" if (row["ocr_recall"] or 0) < 0.99 else ""))
print(json.dumps(out["summary"], ensure_ascii=False))
