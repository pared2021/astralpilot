"""实测"无 OCR 产品路径"（产品真实配置，不强制 OCR）在真实帧上的识别结果 + 逐模板分数矩阵。

这是产品 200ms 预算对应的路径：模板 + NN，不跑整屏 OCR。
用法：
    python scripts/measure_real_fast_path.py --out data/reports/round16/_probe_no_ocr_matrix.json

只读：不改素材、不改界面图、不发任何输入。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.config import Config  # noqa: E402
from astralpilot.core.types import Frame  # noqa: E402
from astralpilot.cognition.state import FusionConfig, StateEstimator  # noqa: E402
from astralpilot.perception.assets import AssetStore  # noqa: E402
from astralpilot.runtime.bootstrap import build_perception, build_screen_graph  # noqa: E402

FROZEN = ROOT / "data" / "reports" / "round04" / "frozen_test_set.json"


def main() -> int:
    parser = argparse.ArgumentParser(description="无 OCR 快路径在真实帧上的识别实测")
    parser.add_argument("--manifest", default=str(FROZEN), help="带标签真实帧清单")
    parser.add_argument("--out", default=str(ROOT / "data/reports/round16/_probe_no_ocr_matrix.json"))
    parser.add_argument("--skip-template-matrix", action="store_true",
                        help="跳过逐模板全帧打分（标定用；大清单上很慢）")
    parser.add_argument("--no-ocr", action="store_true",
                        help="完全关掉 OCR：只量『纯模板』判定能力（产品策略在弱命中时会自己触发整屏 OCR，很慢）")
    args = parser.parse_args()

    frames = json.loads(Path(args.manifest).read_text(encoding="utf-8"))["frames"]
    cfg = Config.load()
    graph = build_screen_graph(cfg)
    store = AssetStore(root=Path("assets/templates").resolve(), namespaces=("real",))
    store.load_index(force=True)
    perception = build_perception(cfg, store, graph)
    if args.no_ocr:
        from astralpilot.perception.fusion import PerceptionConfig

        perception.cfg.enable_ocr = False
    estimator = StateEstimator(graph, FusionConfig())

    import cv2

    real_ids = sorted(store.template_ids())
    rows = []
    for spec in frames:
        path = Path(spec["path"])
        image = cv2.imread(str(path))
        if image is None:
            continue
        frame = Frame(image=image)
        perc = perception.perceive(frame)
        estimate = estimator.estimate(perc)
        scores = {}
        if not args.skip_template_matrix:
            for tid in real_ids:
                hits = perception.matcher.match_one(frame, tid, threshold=0.0)
                scores[tid] = round(max((h.score for h in hits), default=0.0), 4)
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

    out = {
        "mode": "real_frame_no_ocr_matrix",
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
    for tid in (() if args.skip_template_matrix else real_ids):
        own = {}
        for label in out["by_label"]:
            subset = [r for r in rows if r["label"] == label]
            own[label] = max((r["template_scores"][tid] for r in subset), default=0.0)
        out["template_matrix"][tid] = {
            "per_label_max": own,
            "overall_max": max(own.values()) if own else 0.0,
        }
    dest = Path(args.out)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    total = sum(v["correct_no_ocr"] for v in out["by_label"].values())
    print(json.dumps({"samples": len(rows), "correct_no_ocr": total,
                      "by_label": out["by_label"]}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
