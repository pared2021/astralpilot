"""round19 探查：按钮**实例级**识别的裁剪策略对比（纯文字 vs 带上下文）。

问题：daily_training 的某个"前往"按钮真值 29 帧，只命中 9 帧（min 0.2139），
      同页多个同形按钮 + 启用/禁用状态 → 纯文字裁剪分不出实例。
对比三种裁剪在同一组真值帧上的召回与负对照：
  text    : 只裁文字
  ctx20   : 文字 + 20px 上下文
  ctx40   : 文字 + 40px 上下文
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path("D:/xiix")
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

from astralpilot.core.types import Frame  # noqa: E402
from astralpilot.perception.ocr import OcrConfig, OcrEngine  # noqa: E402

GT = json.loads((ROOT / "data/reports/round18/button_gt.json").read_text(encoding="utf-8"))
MAN = json.loads((ROOT / "data/reports/round17/manifest_weak_186.json").read_text(encoding="utf-8"))
label_by_path = {f["path"]: f["label"] for f in MAN["frames"]}

ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
frames = {}
for entry in GT["buttons"]:
    for path in entry["frame_paths"]:
        if path not in frames:
            image = cv2.imread(path)
            if image is not None:
                frames[path] = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def locate(path: str, text: str):
    image = cv2.imread(path)
    hits = ocr.recognize(Frame(image=image), None, force=True)
    best = None
    for hit in hits:
        if text in hit.text:
            if best is None or hit.score > best.score:
                best = hit
    return None if best is None else best.rect


def score(tpl, gray, rect, pad=30):
    x0 = max(0, rect.x - pad)
    y0 = max(0, rect.y - pad)
    x1 = min(gray.shape[1], rect.x + rect.w + pad)
    y1 = min(gray.shape[0], rect.y + rect.h + pad)
    roi = gray[y0:y1, x0:x1]
    if roi.shape[0] < tpl.shape[0] or roi.shape[1] < tpl.shape[1]:
        return 0.0
    return float(cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED).max())


targets = [e for e in GT["buttons"] if e["button_text"] == "前往" and e["screen_id"] == "daily_training"]
out = []
for entry in targets:
    rect = locate(entry["frame_paths"][0], entry["button_text"])
    if rect is None:
        continue
    src_gray = frames[entry["frame_paths"][0]]
    variants = {}
    for name, pad in (("text", 0), ("ctx20", 20), ("ctx40", 40)):
        x0 = max(0, rect.x - pad)
        y0 = max(0, rect.y - pad)
        x1 = min(src_gray.shape[1], rect.x + rect.w + pad)
        y1 = min(src_gray.shape[0], rect.y + rect.h + pad)
        tpl = src_gray[y0:y1, x0:x1]
        hits = 0
        scores = []
        for path in entry["frame_paths"]:
            gray = frames.get(path)
            if gray is None:
                continue
            s = score(tpl, gray, rect, pad=30)
            scores.append(s)
            if s >= 0.9:
                hits += 1
        negs = []
        for path, gray in frames.items():
            if path in set(entry["frame_paths"]):
                continue
            negs.append((score(tpl, gray, rect, pad=30), path))
        negs.sort(reverse=True)
        cross = [n for n in negs if label_by_path.get(n[1]) != entry["screen_id"]]
        variants[name] = {
            "recall": f"{hits}/{len(entry['frame_paths'])}",
            "min": round(min(scores), 4) if scores else None,
            "neg_max_same": round(negs[0][0], 4) if negs else None,
            "neg_max_cross": round(cross[0][0], 4) if cross else None,
            "cross_fp": bool(cross and cross[0][0] >= 0.9),
        }
    out.append({"screen": entry["screen_id"], "text": entry["button_text"],
                "gt_frames": entry["frames"], "rect": list(rect.as_tuple()), "variants": variants})
    print("===", entry["screen_id"], entry["button_text"], entry["frames"], list(rect.as_tuple()))
    for name, v in variants.items():
        print("   {:<6} recall={:<8} min={:<8} neg_same={:<8} neg_cross={:<8} cross_fp={}".format(
            name, v["recall"], v["min"], v["neg_max_same"], v["neg_max_cross"], v["cross_fp"]))

dest = ROOT / "data/reports/round19/_probe_button_context.json"
dest.parent.mkdir(parents=True, exist_ok=True)
dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
