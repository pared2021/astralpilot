"""扫真实语料，逐帧做 OCR，把"标题候选文字 + 像素矩形"落盘（可复跑工具）。

用途：
  1. 给还没有真实锚点的界面找排他标题（round16 的方法）；
  2. 给未标注的真实帧打上"界面候选标签"，扩大可用素材。

只读：只截图不写素材、不发输入。
用法：
    python scripts/ocr_corpus_titles.py --out data/reports/round17/corpus_titles.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

from astralpilot.core.types import Frame  # noqa: E402
from astralpilot.perception.ocr import OcrConfig, OcrEngine  # noqa: E402

CORPUS_DIRS = [
    "data/reports/objective_rounds/objective_011_final_handoff/live_session",
    "data/real_frames",
    "data/user_provided_real",
    "data/user_screenshot_imports",
]
#: 含账号信息的文字：只登记不裁剪
FORBIDDEN_MARKERS = ("UID:", "@")


def collect() -> dict:
    seen = {}
    for rel in CORPUS_DIRS:
        base = ROOT / rel
        if not base.exists():
            continue
        for path in sorted(base.rglob("*.png")):
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            seen.setdefault(digest, path)
    return seen


def main() -> int:
    parser = argparse.ArgumentParser(description="真实语料逐帧 OCR 标题扫描")
    parser.add_argument("--out", default=str(ROOT / "data/reports/round17/corpus_titles.json"))
    parser.add_argument("--min-score", type=float, default=0.95)
    args = parser.parse_args()

    ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
    frames = collect()
    print("frames", len(frames), flush=True)
    rows = []
    for digest, path in frames.items():
        image = cv2.imread(str(path))
        if image is None:
            continue
        started = time.perf_counter()
        hits = ocr.recognize(Frame(image=image), None, force=True)
        cost = (time.perf_counter() - started) * 1000
        items = []
        for hit in hits:
            if hit.score < args.min_score:
                continue
            text = hit.text
            if any(marker in text for marker in FORBIDDEN_MARKERS):
                continue
            items.append({"text": text, "score": round(float(hit.score), 3),
                           "rect": list(hit.rect.as_tuple())})
        rows.append({"sha256": digest, "frame": str(path.relative_to(ROOT)),
                     "ocr_ms": round(cost, 1), "texts": items})
        print("done", path.name, len(items), flush=True)
    dest = Path(args.out)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"frames": len(rows), "out": str(dest)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
