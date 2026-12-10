"""round17：为什么 phone_menu / task_menu / dialog 帧在纯模板路径下被 world 抢走？逐模板 ROI 分数对比。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path("D:/xiix")
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

from astralpilot.perception.assets import AssetStore  # noqa: E402

MANIFEST = json.loads((ROOT / "data/reports/round17/manifest_weak_186.json").read_text(encoding="utf-8"))
store = AssetStore(root=Path("assets/templates").resolve(), namespaces=("real",))
store.load_index(force=True)

by_label = {}
for frame in MANIFEST["frames"]:
    by_label.setdefault(frame["label"], []).append(frame)

samples = {}
for label in ("phone_menu", "task_menu", "dialog", "map", "world"):
    if label in by_label:
        samples[label] = by_label[label][0]

tpls = {}
for tid in sorted(store.template_ids()):
    asset = store.get(tid)
    store.ensure_loaded(asset)
    if asset.gray is not None and asset.rect is not None:
        tpls[tid] = (asset.gray, asset.rect, asset.search_pad, asset.threshold)

out = {}
for label, spec in samples.items():
    image = cv2.imread(spec["path"])
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    rows = []
    for tid, (tpl, rect, pad, thr) in tpls.items():
        x0 = max(0, rect.x - pad); y0 = max(0, rect.y - pad)
        x1 = min(gray.shape[1], rect.x + rect.w + pad); y1 = min(gray.shape[0], rect.y + rect.h + pad)
        roi = gray[y0:y1, x0:x1]
        if roi.shape[0] < tpl.shape[0] or roi.shape[1] < tpl.shape[1]:
            continue
        score = round(float(cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED).max()), 4)
        rows.append({"template": tid, "score": score, "threshold": thr, "hits": score >= thr})
    rows.sort(key=lambda r: -r["score"])
    out[label] = {"frame": spec["path"], "top": rows[:6]}
    print("===", label, spec["path"].split("\\")[-1])
    for row in rows[:6]:
        print("   {:<48} score={:<8} thr={:<6} hits={}".format(
            row["template"], row["score"], row["threshold"], row["hits"]))

dest = ROOT / "data/reports/round17/_probe_why_world_wins.json"
dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
