"""round15：列出 real/map/title_real 在全域真实语料上分数 >= 0.80 的全部帧（负对照清单）。"""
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
    seen: dict[str, Path] = {}
    for rel in CORPUS_DIRS:
        base = ROOT / rel
        if not base.exists():
            continue
        for path in sorted(base.rglob("*.png")):
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            seen.setdefault(digest, path)
    rows = []
    for path in seen.values():
        image = cv2.imread(str(path))
        if image is None:
            continue
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        if gray.shape[0] < tpl.shape[0] or gray.shape[1] < tpl.shape[1]:
            continue
        score = float(cv2.matchTemplate(gray, tpl, cv2.TM_CCOEFF_NORMED).max())
        rows.append((round(score, 4), str(path.relative_to(ROOT))))
    rows.sort(reverse=True)
    hits = [r for r in rows if r[0] >= 0.80]
    out = {
        "template": TARGET,
        "corpus_frames": len(rows),
        "hits_ge_0_80": len(hits),
        "hits": [{"score": s, "frame": f} for s, f in hits],
        "near_miss_0_78_0_80": [{"score": s, "frame": f} for s, f in rows if 0.78 <= s < 0.80],
        "max_below_0_80": max((r[0] for r in rows if r[0] < 0.80), default=None),
    }
    dest = ROOT / "data" / "reports" / "round15" / "_probe_map_title_hits.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"corpus": len(rows), "hits_ge_0_80": len(hits),
                      "max_below_0_80": out["max_below_0_80"]}, ensure_ascii=False))
    for s, f in hits:
        print(f"  {s}  {f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())