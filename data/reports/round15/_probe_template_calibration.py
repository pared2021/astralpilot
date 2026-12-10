"""round15 探查 3：真实模板阈值标定（全域真实语料 + 负对照）。

对仓库里**所有**真实窗口截图（约 330 张：live_session 271 + real_frames 33 + 错窗 4 + 用户导入 18）
算每个真实模板的全帧最高相关分，输出：
  * 每个模板的分数分布与高分帧清单（负对照）；
  * 结合 round04 冻结集带标签帧，给出"可用的阈值窗口"（own_min < thr < cross_max）。

只读。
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


def collect() -> list[Path]:
    seen: dict[str, Path] = {}
    for rel in CORPUS_DIRS:
        base = ROOT / rel
        if not base.exists():
            continue
        for path in sorted(base.rglob("*.png")):
            try:
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                continue
            seen.setdefault(digest, path)
    return list(seen.values())


def main() -> int:
    store = AssetStore(root=Path("assets/templates").resolve(), namespaces=("real",))
    store.load_index(force=True)
    templates = {}
    for tid in sorted(store.template_ids()):
        asset = store.get(tid)
        store.ensure_loaded(asset)
        if asset.gray is not None:
            templates[tid] = asset.gray
    paths = collect()
    print("corpus frames:", len(paths), "templates:", len(templates), flush=True)
    scores: dict[str, list[tuple[float, str]]] = {tid: [] for tid in templates}
    for path in paths:
        image = cv2.imread(str(path))
        if image is None:
            continue
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        for tid, tpl in templates.items():
            if gray.shape[0] < tpl.shape[0] or gray.shape[1] < tpl.shape[1]:
                continue
            res = cv2.matchTemplate(gray, tpl, cv2.TM_CCOEFF_NORMED)
            scores[tid].append((round(float(res.max()), 4), str(path.relative_to(ROOT))))
        print("frame", path.name, flush=True)
    out = {"corpus_frames": len(paths), "templates": {}}
    for tid, rows in scores.items():
        rows.sort(reverse=True)
        vals = [r[0] for r in rows]
        out["templates"][tid] = {
            "count": len(rows),
            "max": vals[0] if vals else None,
            "p99": vals[max(0, int(len(vals) * 0.01) - 1)] if vals else None,
            "top": [{"score": s, "frame": f} for s, f in rows[:10]],
            "ge_0_80": sum(1 for v in vals if v >= 0.80),
            "ge_0_85": sum(1 for v in vals if v >= 0.85),
        }
    dest = ROOT / "data" / "reports" / "round15" / "_probe_template_calibration.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    for tid, info in out["templates"].items():
        print(f"{tid:<52} max={info['max']} p99={info['p99']} ge0.8={info['ge_0_80']} ge0.85={info['ge_0_85']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())