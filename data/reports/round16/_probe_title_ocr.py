"""round16 探查 1：在缺真实锚点的三个界面的真实帧上，用 OCR 找"界面标题文字"的像素区域。

目标：mail / daily_training / daily_reward 目前**零真实锚点** → 无 OCR 快路径认不出（0/2、0/3、0/2）。
思路：界面标题文字是最天然的排他锚点（"邮箱"/"邮件"、"每日实训"、"获得物品"）。
本探针只输出"文字 -> 像素矩形"候选，不写素材。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

from astralpilot.core.types import Frame  # noqa: E402
from astralpilot.perception.ocr import OcrConfig, OcrEngine  # noqa: E402

FROZEN = ROOT / "data" / "reports" / "round04" / "frozen_test_set.json"
TARGET_LABELS = ("mail", "daily_training", "daily_reward")


def main() -> int:
    frames = json.loads(FROZEN.read_text(encoding="utf-8"))["frames"]
    ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
    rows = []
    for spec in frames:
        if spec["label"] not in TARGET_LABELS:
            continue
        path = Path(spec["path"])
        image = cv2.imread(str(path))
        if image is None:
            continue
        frame = Frame(image=image)
        hits = ocr.recognize(frame, None, force=True)
        items = []
        for hit in hits:
            if hit.score < 0.6:
                continue
            items.append({"text": hit.text, "score": round(float(hit.score), 3),
                          "rect": list(hit.rect.as_tuple())})
        rows.append({"label": spec["label"], "name": path.name, "hits": items})
        print(f"{spec['label']:<16} {path.name:<24} {len(items)} hits", flush=True)
        for item in items[:14]:
            print("   ", json.dumps(item, ensure_ascii=False), flush=True)
    dest = ROOT / "data" / "reports" / "round16" / "_probe_title_ocr.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())