"""round29 探查：给缺锚点的界面（dialog / esc_menu）从真实帧裁候选锚点，并量判别力。

候选（来自 round17 的弱标注语料，位置稳定）：
  dialog   "Enter"  [79, 961, 73, 34]   26 帧漂移 0
  esc_menu "设置"   [100, 36, 46, 30]   15 帧漂移 3

判别力口径与运行时一致：登记 rect 附近 search_pad=30 内匹配（ROI）。
只写临时裁图，不进正式素材索引；判别力不够就丢弃。
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

MANIFEST = ROOT / "data/reports/round17/manifest_weak_186.json"
CORPUS_DIRS = [
    "data/reports/objective_rounds/objective_011_final_handoff/live_session",
    "data/real_frames",
    "data/real_captures",
    "data/user_provided_real",
    "data/user_screenshot_imports",
]
CANDIDATES = {
    "dialog": {"text": "Enter", "rect": [79, 961, 73, 34]},
    "esc_menu": {"text": "设置", "rect": [100, 36, 46, 30]},
}


def roi_score(tpl: np.ndarray, gray, rect, pad: int = 30) -> float:
    x, y, w, h = rect
    x0 = max(0, x - pad); y0 = max(0, y - pad)
    x1 = min(gray.shape[1], x + w + pad); y1 = min(gray.shape[0], y + h + pad)
    roi = gray[y0:y1, x0:x1]
    if roi.shape[0] < tpl.shape[0] or roi.shape[1] < tpl.shape[1]:
        return 0.0
    return float(cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED).max())


def main() -> int:
    import numpy as np  # noqa: F401

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    frames_by_label = {}
    for frame in manifest["frames"]:
        frames_by_label.setdefault(frame["label"], []).append(frame["path"])

    seen = {}
    for rel in CORPUS_DIRS:
        base = ROOT / rel
        if not base.exists():
            continue
        for path in sorted(base.rglob("*.png")):
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            seen.setdefault(digest, path)
    label_by_path = {}
    for label, paths in frames_by_label.items():
        for path in paths:
            label_by_path[str(Path(path).resolve()).lower()] = label

    out = {"corpus_frames": len(seen), "candidates": {}}
    for screen_id, spec in CANDIDATES.items():
        sources = frames_by_label.get(screen_id) or []
        if not sources:
            out["candidates"][screen_id] = {"status": "no_source_frame"}
            continue
        src_path = sources[0]
        src = cv2.imread(str(src_path))
        if src is None:
            out["candidates"][screen_id] = {"status": "source_unreadable"}
            continue
        x, y, w, h = spec["rect"]
        tpl = cv2.cvtColor(src[y:y + h, x:x + w], cv2.COLOR_BGR2GRAY)
        tmp = ROOT / "data/reports/round29" / f"cand_{screen_id}.png"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(tmp), tpl)
        positives, negatives = [], []
        for digest, path in seen.items():
            image = cv2.imread(str(path))
            if image is None:
                continue
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            score = round(roi_score(tpl, gray, spec["rect"]), 4)
            label = label_by_path.get(str(path.resolve()).lower())
            if label == screen_id:
                positives.append((score, str(path.relative_to(ROOT))))
            else:
                negatives.append((score, str(path.relative_to(ROOT)), label))
        positives.sort(reverse=True)
        negatives.sort(reverse=True)
        pos_min = positives[-1][0] if positives else None
        neg_max = negatives[0][0] if negatives else None
        out["candidates"][screen_id] = {
            "text": spec["text"],
            "rect": spec["rect"],
            "source_frame": str(Path(src_path).relative_to(ROOT)),
            "positive_frames": len(positives),
            "positive_min": pos_min,
            "positive_max": positives[0][0] if positives else None,
            "negative_max": neg_max,
            "negative_top": [{"score": s, "frame": f, "label": lb} for s, f, lb in negatives[:5]],
            # 只看"正样本最低 > 负样本最高"不够：窗口可能只有 0.0005（等于没有区分力）。
            # 判定要求窗口宽度 >= 0.05，否则这个锚点不该接进图。
            "window_ok": bool(positives and negatives and neg_max < pos_min
                             and (pos_min - neg_max) >= 0.05),
            "margin": round((pos_min - neg_max), 4) if (positives and negatives) else None,
            "usable": bool(positives and negatives and neg_max < pos_min
                           and (pos_min - neg_max) >= 0.05),
        }
        print(screen_id, json.dumps(out["candidates"][screen_id], ensure_ascii=False)[:600])
    dest = ROOT / "data/reports/round29/_probe_candidate_anchors.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
