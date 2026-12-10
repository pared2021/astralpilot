"""round15：按**运行时口径**（期望位置 ± search_pad 区域内匹配）重算 real/map/title_real 的分数分布。

运行时 match_many 用 use_expected_rect=True，只在登记 rect 附近搜；全帧最大值可能来自无关位置。
这一步决定阈值窗口到底有多宽。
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
TARGET = "real/map/title_real"


def main() -> int:
    store = AssetStore(root=Path("assets/templates").resolve(), namespaces=("real",))
    store.load_index(force=True)
    asset = store.get(TARGET)
    store.ensure_loaded(asset)
    tpl = asset.gray
    rect = asset.rect
    print("rect", rect.as_tuple() if rect else None, "search_pad", asset.search_pad)
    seen: dict[str, Path] = {}
    for rel in CORPUS_DIRS:
        base = ROOT / rel
        if not base.exists():
            continue
        for path in sorted(base.rglob("*.png")):
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            seen.setdefault(digest, path)
    rows = []
    pad = asset.search_pad
    for path in seen.values():
        image = cv2.imread(str(path))
        if image is None:
            continue
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        if rect is None:
            continue
        x0 = max(0, rect.x - pad); y0 = max(0, rect.y - pad)
        x1 = min(gray.shape[1], rect.x + rect.w + pad); y1 = min(gray.shape[0], rect.y + rect.h + pad)
        roi = gray[y0:y1, x0:x1]
        if roi.shape[0] < tpl.shape[0] or roi.shape[1] < tpl.shape[1]:
            continue
        score = float(cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED).max())
        rows.append((round(score, 4), str(path.relative_to(ROOT))))
    rows.sort(reverse=True)
    hits = [r for r in rows if r[0] >= 0.78]
    out = {"template": TARGET, "mode": "runtime_roi", "corpus_frames": len(rows),
           "hits_ge_0_78": len(hits),
           "hits": [{"score": s, "frame": f} for s, f in hits],
           "max_below_0_78": max((r[0] for r in rows if r[0] < 0.78), default=None)}
    dest = ROOT / "data" / "reports" / "round15" / "_probe_map_title_roi.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"corpus": len(rows), "hits_ge_0_78": len(hits),
                      "max_below_0_78": out["max_below_0_78"]}, ensure_ascii=False))
    for s, f in hits[:30]:
        print(f"  {s}  {f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())