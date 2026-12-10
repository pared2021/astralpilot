"""round15 探查（v2）：真实画面在无 OCR 产品路径下的识别结果 + 真实模板全帧分数矩阵。

v1 用 matcher.match_one 全帧逐模板打分太慢（>600s 超时），改用 cv2.matchTemplate 直接算
TM_CCOEFF_NORMED 的全帧最大值（与裁剪探针同口径）。
只读：不改素材、不改界面图、不发任何输入。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from astralpilot.core.config import Config  # noqa: E402
from astralpilot.core.types import Frame  # noqa: E402
from astralpilot.cognition.state import FusionConfig, StateEstimator  # noqa: E402
from astralpilot.perception.assets import AssetStore  # noqa: E402
from astralpilot.runtime.bootstrap import build_perception, build_screen_graph  # noqa: E402

FROZEN = ROOT / "data" / "reports" / "round04" / "frozen_test_set.json"


def max_score(tpl_gray, frame_gray) -> float:
    if tpl_gray is None or tpl_gray.size == 0:
        return 0.0
    if frame_gray.shape[0] < tpl_gray.shape[0] or frame_gray.shape[1] < tpl_gray.shape[1]:
        return 0.0
    res = cv2.matchTemplate(frame_gray, tpl_gray, cv2.TM_CCOEFF_NORMED)
    return float(res.max())


def main() -> int:
    frames = json.loads(FROZEN.read_text(encoding="utf-8"))["frames"]
    cfg = Config.load()
    graph = build_screen_graph(cfg)
    store = AssetStore(root=Path("assets/templates").resolve(), namespaces=("real",))
    store.load_index(force=True)
    perception = build_perception(cfg, store, graph)
    estimator = StateEstimator(graph, FusionConfig())

    tpls = {}
    for tid in sorted(store.template_ids()):
        asset = store.get(tid)
        store.ensure_loaded(asset)
        if asset.gray is None:
            continue
        tpls[tid] = asset.gray

    rows = []
    for spec in frames:
        path = Path(spec["path"])
        image = cv2.imread(str(path))
        if image is None:
            continue
        frame = Frame(image=image)
        perc = perception.perceive(frame)
        estimate = estimator.estimate(perc)
        gray = cv2.cvtColor(frame.logical, cv2.COLOR_BGR2GRAY)
        scores = {tid: round(max_score(tpl, gray), 4) for tid, tpl in tpls.items()}
        rows.append({
            "label": spec["label"],
            "name": path.name,
            "screen_id": estimate.primary,
            "known": bool(estimate.known),
            "confidence": round(float(estimate.confidence), 4),
            "ocr_ran": bool(perc.texts),
            "elapsed_ms": {k: round(float(v), 2) for k, v in (perc.elapsed_ms or {}).items()},
            "template_scores": scores,
        })
        print("done", path.name, estimate.primary, flush=True)

    out = {
        "mode": "round15_real_frame_no_ocr_matrix",
        "policy": "bootstrap.build_perception 默认预算（不强制 OCR）",
        "frames": rows,
        "by_label": {},
        "template_matrix": {},
    }
    for label in sorted({r["label"] for r in rows}):
        subset = [r for r in rows if r["label"] == label]
        out["by_label"][label] = {
            "samples": len(subset),
            "correct_no_ocr": sum(1 for r in subset if r["screen_id"] == label),
            "predictions": {p: sum(1 for r in subset if r["screen_id"] == p)
                            for p in sorted({r["screen_id"] for r in subset})},
        }
    for tid in tpls:
        own = {}
        for label in out["by_label"]:
            subset = [r for r in rows if r["label"] == label]
            own[label] = max((r["template_scores"][tid] for r in subset), default=0.0)
        out["template_matrix"][tid] = {
            "per_label_max": own,
            "overall_max": max(own.values()) if own else 0.0,
        }
    dest = ROOT / "data" / "reports" / "round15" / "_probe_no_ocr_matrix.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out["by_label"], ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())