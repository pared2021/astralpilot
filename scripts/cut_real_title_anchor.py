"""从一张真实帧里，按**界面标题文字**自动裁出真实锚点并登记进素材索引。

用途：给还没有真实锚点的界面（mail / daily_training / daily_reward ...）补锚点。
界面标题文字是天然排他锚点（实测：自有帧 0.9993~1.0，其它界面最高 0.358）。

用法：
    python scripts/cut_real_title_anchor.py --image <真实帧> --screen mail --text 邮箱 \
        --name title_real --kind title --threshold 0.9

只读输入帧；写入 assets/templates/real/<screen>/<name>_<ns>.png + index.yaml + thresholds.yaml。
不使用任何含账号信息的像素（本工具只按给定文字裁，不做全屏搜索）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

from astralpilot.core.config import ASSETS_DIR  # noqa: E402
from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.core.types import Frame, Rect  # noqa: E402
from astralpilot.perception.ocr import OcrConfig, OcrEngine  # noqa: E402
from scripts.capture_templates import save_template  # noqa: E402

ensure_utf8_stdio()

#: 明确禁止作为锚点来源的像素（账号标识）
FORBIDDEN_MARKERS = ("UID:", "@", "米游社")


def find_text_rect(frame: Frame, text: str, min_score: float) -> Rect:
    ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
    hits = ocr.recognize(frame, None, force=True)
    best = None
    for hit in hits:
        if hit.score < min_score:
            continue
        if text not in hit.text:
            continue
        if any(marker in hit.text for marker in FORBIDDEN_MARKERS):
            continue
        if best is None or hit.score > best.score:
            best = hit
    if best is None:
        raise SystemExit(f"没找到文字 {text!r}（score >= {min_score}）")
    return best.rect


def main() -> int:
    ap = argparse.ArgumentParser(description="按标题文字从真实帧裁真实锚点")
    ap.add_argument("--image", required=True)
    ap.add_argument("--screen", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--text", required=True, help="界面标题文字（会在这张帧里定位它的像素区域）")
    ap.add_argument("--kind", default="title", choices=("button", "icon", "title", "text"))
    ap.add_argument("--threshold", type=float, default=0.9)
    ap.add_argument("--min-score", type=float, default=0.9, help="OCR 命中该文字的最低置信度")
    ap.add_argument("--pad", type=int, default=0, help="裁剪时四周留白像素")
    ap.add_argument("--out", default=None, help="可选：把登记结果写到该 JSON")
    args = ap.parse_args()

    image_path = Path(args.image)
    if not image_path.is_file():
        raise SystemExit(f"图片不存在：{image_path}")
    image = cv2.imread(str(image_path))
    if image is None:
        raise SystemExit(f"图片读不出来：{image_path}")
    frame = Frame(image=image)
    rect = find_text_rect(frame, args.text, args.min_score)
    if args.pad:
        rect = Rect(rect.x - args.pad, rect.y - args.pad, rect.w + 2 * args.pad, rect.h + 2 * args.pad)
    if any(marker in args.text for marker in FORBIDDEN_MARKERS):
        raise SystemExit(f"拒绝使用含账号信息的文字：{args.text!r}")

    entry = save_template(image, rect, ASSETS_DIR / "templates", args.screen, args.name,
                           args.text, args.text, args.threshold, args.kind)
    path = Path(entry["path"])
    result = {
        **entry,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "source_image": str(image_path),
        "source_sha256": hashlib.sha256(image_path.read_bytes()).hexdigest(),
        "located_text": args.text,
    }
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
