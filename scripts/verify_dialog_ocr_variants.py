"""真实 dialog 帧 OCR 变体验证；只读离线，不连接游戏、不发送输入。"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.core.types import Frame, OcrHit, Rect  # noqa: E402
from astralpilot.perception.ocr import OcrConfig, OcrEngine  # noqa: E402
from scripts.audit_missing_target_frames import read_frame  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402

DIALOG_SEMANTIC_GROUPS = (
    ("我如何遇到你的父亲", "与同伴们商讨对策"),
    ("Enter", "旁听"),
    ("前往", "浸花温泉"),
)

DEFAULT_VARIANTS = (
    {"name": "full_none", "roi": None, "preprocess": "none", "scale": 1.0},
    {"name": "full_auto", "roi": None, "preprocess": "auto", "scale": 1.0},
    {"name": "full_binarize", "roi": None, "preprocess": "binarize", "scale": 1.0},
    {"name": "graph_roi_none", "roi": (260, 700, 1500, 340), "preprocess": "none", "scale": 1.0},
    {"name": "graph_roi_auto", "roi": (260, 700, 1500, 340), "preprocess": "auto", "scale": 1.0},
    {"name": "graph_roi_binarize", "roi": (260, 700, 1500, 340), "preprocess": "binarize", "scale": 1.0},
    {"name": "left_roi_none", "roi": (40, 760, 1450, 260), "preprocess": "none", "scale": 1.0},
    {"name": "left_roi_auto", "roi": (40, 760, 1450, 260), "preprocess": "auto", "scale": 1.0},
    {"name": "left_roi_binarize", "roi": (40, 760, 1450, 260), "preprocess": "binarize", "scale": 1.0},
    {"name": "subtitle_roi_auto", "roi": (40, 800, 900, 140), "preprocess": "auto", "scale": 1.0},
    {"name": "subtitle_roi_binarize", "roi": (40, 800, 900, 140), "preprocess": "binarize", "scale": 1.0},
    {"name": "bottom_roi_auto", "roi": (0, 680, 1920, 400), "preprocess": "auto", "scale": 1.0},
    {"name": "bottom_roi_binarize", "roi": (0, 680, 1920, 400), "preprocess": "binarize", "scale": 1.0},
    {"name": "left_roi_auto_2x", "roi": (40, 760, 1450, 260), "preprocess": "auto", "scale": 2.0},
    {"name": "subtitle_roi_auto_2x", "roi": (40, 800, 900, 140), "preprocess": "auto", "scale": 2.0},
    {"name": "graph_roi_binarize_2x", "roi": (260, 700, 1500, 340), "preprocess": "binarize", "scale": 2.0},
)


def normalize_text(text: str) -> str:
    return re.sub(r"[\s:：,，。.!！?？、\-—_]+", "", str(text or ""))


def match_semantic(
    hits: Sequence[OcrHit], min_score: float = 0.8,
) -> tuple[bool, list[str], list[str]]:
    eligible = [hit for hit in hits if float(hit.score) >= min_score and hit.text.strip()]
    texts = [normalize_text(hit.text) for hit in eligible]
    matched: list[str] = []
    for group in DIALOG_SEMANTIC_GROUPS:
        if all(any(text == normalize_text(term) for text in texts) for term in group):
            matched.append("+".join(group))
    return bool(matched), [hit.text for hit in eligible], matched


def _prepared_image(
    frame: Frame, roi: Rect | None, scale: float, preprocess: str, ocr: OcrEngine,
) -> np.ndarray:
    image = frame.logical
    if roi is not None:
        rc = roi.clamped()
        image = image[rc.y:rc.y2, rc.x:rc.x2]
    if scale != 1.0:
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return ocr._preprocess(image, preprocess)


def recognize_variant(
    frame: Frame,
    variant: dict[str, Any],
    ocr: OcrEngine,
    *,
    min_score: float = 0.8,
) -> tuple[list[OcrHit], np.ndarray, float]:
    roi = Rect(*variant["roi"]) if variant.get("roi") else None
    scale = float(variant.get("scale", 1.0))
    preprocess = str(variant.get("preprocess", "auto"))
    started = time.perf_counter()
    if scale == 1.0:
        hits = ocr.recognize(
            frame,
            regions=[roi] if roi is not None else None,
            force=True,
            preprocess=preprocess,
        )
    else:
        if roi is None:
            raise ValueError("放大变体必须指定 ROI")
        image = _prepared_image(frame, roi, scale, preprocess, ocr)
        hits = [
            ocr._to_hit(box, text, score, 0, 0, 1.0)
            for box, text, score in ocr._run_raw(image)
            if score >= min_score and text.strip()
        ]
    elapsed_ms = (time.perf_counter() - started) * 1000
    prepared = _prepared_image(frame, roi, scale, preprocess, ocr)
    return list(hits), prepared, elapsed_ms


def run_variants(
    image_path: str | Path,
    *,
    variants: Sequence[dict[str, Any]] = DEFAULT_VARIANTS,
    min_score: float = 0.8,
    ocr_factory: Any = OcrEngine,
) -> dict[str, Any]:
    if not 0 <= min_score <= 1:
        raise ValueError("min_score 必须位于 [0, 1]")
    names = [str(item["name"]) for item in variants]
    if len(names) != len(set(names)):
        raise ValueError("变体名称必须唯一")
    frame = read_frame(Path(image_path))
    ocr = ocr_factory(OcrConfig(
        enabled=True,
        min_interval=0.0,
        cache_seconds=0.0,
        min_score=min_score,
        preprocess="none",
    ))
    rows: list[dict[str, Any]] = []
    for variant in variants:
        name = str(variant["name"])
        try:
            hits, prepared, elapsed_ms = recognize_variant(
                frame, variant, ocr, min_score=min_score,
            )
            semantic, texts, matched = match_semantic(hits, min_score)
            rows.append({
                "name": name,
                "roi": list(variant["roi"]) if variant.get("roi") else None,
                "preprocess": variant.get("preprocess"),
                "scale": float(variant.get("scale", 1.0)),
                "text_count": len(hits),
                "texts": [hit.text for hit in hits],
                "ocr": [
                    {"text": hit.text, "score": round(float(hit.score), 5),
                     "rect": list(hit.rect.as_tuple())}
                    for hit in hits
                ],
                "semantic_match": semantic,
                "matched_groups": matched,
                "elapsed_ms": round(elapsed_ms, 2),
                "prepared_shape": list(prepared.shape),
                "error": None,
            })
        except Exception as exc:  # noqa: BLE001
            rows.append({
                "name": name,
                "roi": list(variant["roi"]) if variant.get("roi") else None,
                "preprocess": variant.get("preprocess"),
                "scale": float(variant.get("scale", 1.0)),
                "semantic_match": False,
                "matched_groups": [],
                "elapsed_ms": None,
                "error_type": type(exc).__name__,
                "error": str(exc),
            })
    successful = [row for row in rows if not row.get("error")]
    best = max(
        successful,
        key=lambda row: (
            bool(row["semantic_match"]),
            len(row["matched_groups"]),
            sum(item["score"] for item in row.get("ocr", [])) / max(1, row.get("text_count", 0)),
            -float(row.get("elapsed_ms") or 0.0),
        ),
        default=None,
    )
    return {
        "schema_version": 1,
        "mode": "offline_dialog_ocr_variant_verification",
        "image": str(Path(image_path).resolve()),
        "min_ocr_score": min_score,
        "semantic_groups": ["+".join(group) for group in DIALOG_SEMANTIC_GROUPS],
        "variants": rows,
        "summary": {
            "variants_total": len(rows),
            "variants_ok": len(successful),
            "variants_error": len(rows) - len(successful),
            "semantic_match": sum(bool(row["semantic_match"]) for row in rows),
            "best_variant": None if best is None else best["name"],
            "selection_rule": "semantic_match desc, matched_groups desc, mean OCR score desc, elapsed_ms asc",
        },
        "best": best,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "game_window_connected": False,
        "model_trained": False,
        "coverage_counted": False,
        "dataset_imported": False,
    }


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="真实 dialog 帧 OCR 变体验证；不连接游戏、不发送输入")
    parser.add_argument("--image", required=True)
    parser.add_argument("--out-report", required=True)
    parser.add_argument("--out-dir", default="", help="最佳变体预处理图输出目录")
    parser.add_argument("--min-ocr-score", type=float, default=0.8)
    args = parser.parse_args(argv)
    if not 0 <= args.min_ocr_score <= 1:
        parser.error("--min-ocr-score 必须在 0 到 1 之间")

    report = run_variants(args.image, min_score=args.min_ocr_score)
    best = report.get("best")
    if best and best.get("semantic_match"):
        frame = read_frame(Path(args.image))
        ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0, min_score=args.min_ocr_score))
        variant = next(item for item in DEFAULT_VARIANTS if item["name"] == best["name"])
        _, prepared, _ = recognize_variant(frame, variant, ocr, min_score=args.min_ocr_score)
        directory = Path(args.out_dir).resolve() if args.out_dir else Path(args.out_report).resolve().parent
        directory.mkdir(parents=True, exist_ok=True)
        image_path = directory / "best_preprocessed.png"
        if not cv2.imwrite(str(image_path), prepared):
            raise RuntimeError(f"最佳变体图保存失败: {image_path}")
        report["best_preprocessed_image"] = str(image_path)
    out_path = Path(args.out_report).resolve()
    write_report(out_path, report)
    print(json.dumps({
        "report": str(out_path),
        "summary": report["summary"],
        "best": None if best is None else {
            "name": best["name"],
            "semantic_match": best["semantic_match"],
            "matched_groups": best["matched_groups"],
            "text_count": best.get("text_count"),
            "elapsed_ms": best.get("elapsed_ms"),
        },
    }, ensure_ascii=False, indent=2))
    return 0 if report["summary"]["semantic_match"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
