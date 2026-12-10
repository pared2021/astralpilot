"""round15 探查 2：无模板命中时，用"标题区 ROI OCR"能否兜出界面关键词？成本多少？

只读：对 29 张真实帧跑 ROI OCR，打印识别到的文字与耗时。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import yaml  # noqa: E402

from astralpilot.core.types import Frame, Rect  # noqa: E402
from astralpilot.perception.ocr import OcrConfig, OcrEngine  # noqa: E402

FROZEN = ROOT / "data" / "reports" / "round04" / "frozen_test_set.json"


def main() -> int:
    screens = yaml.safe_load((ROOT / "assets/screens/screens.yaml").read_text(encoding="utf-8"))["screens"]
    regions = []
    for node in screens.values():
        for raw in node.get("ocr_regions") or []:
            x, y, w, h = raw
            regions.append(Rect(int(x), int(y), int(w), int(h)))
    unique = []
    for r in regions:
        if r not in unique:
            unique.append(r)
    print("unique ocr regions:", len(unique), [r.as_tuple() for r in unique])

    ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
    frames = json.loads(FROZEN.read_text(encoding="utf-8"))["frames"]
    rows = []
    for spec in frames:
        path = Path(spec["path"])
        image = cv2.imread(str(path))
        if image is None:
            continue
        frame = Frame(image=image)
        import time
        started = time.perf_counter()
        hits = ocr.recognize(frame, unique)
        cost = (time.perf_counter() - started) * 1000
        texts = [(h.text, round(float(h.score), 3)) for h in hits if h.score >= 0.5]
        rows.append({"label": spec["label"], "name": path.name, "roi_ms": round(cost, 1),
                     "texts": texts})
        print(f"{spec['label']:<16} {path.name:<26} {cost:8.1f}ms  {texts[:6]}", flush=True)
    dest = ROOT / "data" / "reports" / "round15" / "_probe_roi_ocr.json"
    dest.write_text(json.dumps({"regions": [r.as_tuple() for r in unique], "frames": rows},
                                ensure_ascii=False, indent=2), encoding="utf-8")
    costs = [r["roi_ms"] for r in rows]
    print(json.dumps({"frames": len(rows), "roi_ms_mean": round(sum(costs) / len(costs), 1),
                      "roi_ms_max": max(costs)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())