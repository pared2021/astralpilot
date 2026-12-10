"""round15 探查 4：全部真实模板在**运行时口径**（期望位置 ± search_pad）下的判别力表。

运行时 match_many(use_expected_rect=True) 只在登记 rect 附近搜，所以判别力必须按这个口径算，
不能拿全帧最大值当依据（round13 的负对照 0.358/0.5488 就是全帧口径）。

输出每个模板：命中簇（>=0.80）/ 负样本最高分 / 建议阈值窗口 / 当前阈值是否偏高或偏低。
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

from astralpilot.perception.assets import AssetStore  # noqa: E402

CORPUS_DIRS = [
    "data/reports/objective_rounds/objective_011_final_handoff/live_session",
    "data/real_frames",
    "data/real_captures",
    "data/user_provided_real",
    "data/user_screenshot_imports",
    "data/template_validation",
]
FROZEN = ROOT / "data" / "reports" / "round04" / "frozen_test_set.json"


def main() -> int:
    store = AssetStore(root=Path("assets/templates").resolve(), namespaces=("real",))
    store.load_index(force=True)
    assets = []
    for tid in sorted(store.template_ids()):
        asset = store.get(tid)
        store.ensure_loaded(asset)
        if asset.gray is not None and asset.rect is not None:
            assets.append((tid, asset))
    labeled = {}
    for spec in json.loads(FROZEN.read_text(encoding="utf-8"))["frames"]:
        labeled[str(Path(spec["path"]).resolve()).lower()] = spec["label"]
    seen: dict[str, Path] = {}
    for rel in CORPUS_DIRS:
        base = ROOT / rel
        if not base.exists():
            continue
        for path in sorted(base.rglob("*.png")):
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            seen.setdefault(digest, path)
    paths = list(seen.values())
    grays = []
    for path in paths:
        image = cv2.imread(str(path))
        if image is None:
            continue
        grays.append((path, cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)))
    print("frames", len(grays), "templates", len(assets), flush=True)
    out = {"corpus_frames": len(grays), "templates": {}}
    for tid, asset in assets:
        tpl = asset.gray
        pad = asset.search_pad
        rows = []
        for path, gray in grays:
            rect = asset.rect
            x0 = max(0, rect.x - pad); y0 = max(0, rect.y - pad)
            x1 = min(gray.shape[1], rect.x + rect.w + pad); y1 = min(gray.shape[0], rect.y + rect.h + pad)
            roi = gray[y0:y1, x0:x1]
            if roi.shape[0] < tpl.shape[0] or roi.shape[1] < tpl.shape[1]:
                continue
            score = round(float(cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED).max()), 4)
            rows.append({"score": score, "frame": str(path.relative_to(ROOT)),
                         "label": labeled.get(str(path.resolve()).lower())})
        rows.sort(key=lambda r: -r["score"])
        hits = [r for r in rows if r["score"] >= 0.80]
        negatives = [r for r in rows if r["score"] < 0.80]
        out["templates"][tid] = {
            "screen_id": asset.screen_id,
            "current_threshold": asset.threshold,
            "hits_ge_0_80": len(hits),
            "hit_min": hits[-1]["score"] if hits else None,
            "hit_max": hits[0]["score"] if hits else None,
            "negative_max": negatives[0]["score"] if negatives else None,
            "negative_labels": sorted({r["label"] for r in negatives if r["label"]}),
            "hit_labels": sorted({r["label"] for r in hits if r["label"]}),
            "top_hits": hits[:6],
            "top_negatives": negatives[:4],
            "verdict": ("threshold_too_high" if hits and asset.threshold > hits[-1]["score"] else
                        ("threshold_too_low" if negatives and asset.threshold <= negatives[0]["score"] else
                         "ok")),
        }
        print(tid, out["templates"][tid]["verdict"], flush=True)
    dest = ROOT / "data" / "reports" / "round15" / "_probe_roi_calibration.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    for tid, info in out["templates"].items():
        print(f"{tid:<48} thr={info['current_threshold']} hit[{info['hit_min']}..{info['hit_max']}]"
              f" n_hit={info['hits_ge_0_80']} neg_max={info['negative_max']} -> {info['verdict']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())