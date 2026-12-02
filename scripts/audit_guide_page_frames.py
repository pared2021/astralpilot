"""只读审计历史真实帧中的“星际和平指南”候选；不连接游戏或输入设备。"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.core.types import Frame  # noqa: E402
from astralpilot.perception.ocr import OcrConfig, OcrEngine  # noqa: E402
from scripts.audit_missing_target_frames import discover_paths, read_frame  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402

GUIDE_TITLE = "星际和平指南"
PRIMARY_TERMS = ("每日实训", "活跃度", "领取奖励")
SUPPORT_TERMS = ("前往",)
STATUSES = ("strong", "semantic_only", "rejected")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="只读审计历史真实帧中的指南页候选")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--root", nargs="+", help="真实截图文件或目录")
    source.add_argument(
        "--source-report",
        action="append",
        help="历史只读审计报告；可重复，从其 inputs 字段读取根路径",
    )
    parser.add_argument("--out", required=True, help="审计报告 JSON 路径")
    parser.add_argument("--max-frames", type=int, default=200)
    parser.add_argument("--min-ocr-score", type=float, default=0.8)
    parser.add_argument("--preprocess", choices=("auto", "none", "binarize"), default="auto")
    args = parser.parse_args(argv)
    if args.max_frames < 1:
        parser.error("--max-frames 必须为正整数")
    if not 0 <= args.min_ocr_score <= 1:
        parser.error("--min-ocr-score 必须在 0 到 1 之间")
    return args


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text)


def load_source_inputs(report_paths: Sequence[str | Path]) -> list[str]:
    inputs: list[str] = []
    for raw_path in report_paths:
        path = Path(raw_path).expanduser().resolve()
        report = json.loads(path.read_text(encoding="utf-8"))
        values = report.get("inputs")
        if not isinstance(values, list) or not values:
            raise ValueError(f"来源报告缺少非空 inputs: {path}")
        for value in values:
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"来源报告 inputs 含非法路径: {path}")
            inputs.append(value)
    return list(dict.fromkeys(inputs))


def _ocr_items(hits: Sequence[Any]) -> list[dict[str, Any]]:
    return [
        {
            "text": str(hit.text),
            "score": round(float(hit.score), 5),
            "rect": list(hit.rect.as_tuple()),
        }
        for hit in hits
    ]


def _best_score(items: Sequence[dict[str, Any]], keyword: str) -> float:
    return max(
        (
            float(item["score"])
            for item in items
            if keyword in _normalize(str(item["text"]))
        ),
        default=0.0,
    )


def classify_guide_page(
    ocr_items: Sequence[dict[str, Any]],
    *,
    min_ocr_score: float = 0.8,
) -> dict[str, Any]:
    if not 0 <= min_ocr_score <= 1:
        raise ValueError("min_ocr_score 必须位于 [0, 1]")
    eligible = [
        item for item in ocr_items
        if float(item.get("score", 0.0)) >= min_ocr_score
    ]
    title_score = _best_score(eligible, GUIDE_TITLE)
    term_scores = {
        term: _best_score(eligible, term)
        for term in (*PRIMARY_TERMS, *SUPPORT_TERMS)
    }
    matched_groups: list[str] = []
    if title_score > 0:
        for term in PRIMARY_TERMS:
            if term_scores[term] > 0:
                matched_groups.append(f"{GUIDE_TITLE}+{term}")
    if term_scores["每日实训"] > 0:
        for term in (*PRIMARY_TERMS[1:], *SUPPORT_TERMS):
            if term_scores[term] > 0:
                matched_groups.append(f"每日实训+{term}")

    if title_score > 0 and any(term_scores[term] > 0 for term in PRIMARY_TERMS):
        status = "strong"
    elif title_score > 0 or (
        term_scores["每日实训"] > 0
        and any(term_scores[term] > 0 for term in (*PRIMARY_TERMS[1:], *SUPPORT_TERMS))
    ):
        status = "semantic_only"
    else:
        status = "rejected"

    keywords = (GUIDE_TITLE, *PRIMARY_TERMS, *SUPPORT_TERMS)
    evidence = [
        item for item in eligible
        if any(keyword in _normalize(str(item["text"])) for keyword in keywords)
    ]
    confidence = max(
        [title_score, *term_scores.values()],
        default=0.0,
    )
    return {
        "status": status,
        "confidence": round(confidence, 5),
        "guide_title_score": round(title_score, 5),
        "term_scores": {key: round(value, 5) for key, value in term_scores.items()},
        "matched_groups": matched_groups,
        "evidence": evidence,
    }


def audit_frames(
    inputs: Sequence[str | Path],
    *,
    max_frames: int = 200,
    min_ocr_score: float = 0.8,
    preprocess: str = "auto",
    recognize_fn: Callable[[Frame], Sequence[Any]] | None = None,
) -> dict[str, Any]:
    if max_frames < 1:
        raise ValueError("max_frames 必须为正整数")
    if not 0 <= min_ocr_score <= 1:
        raise ValueError("min_ocr_score 必须位于 [0, 1]")
    if preprocess not in ("auto", "none", "binarize"):
        raise ValueError("preprocess 必须为 auto/none/binarize")

    paths = discover_paths(inputs)
    groups: dict[str, list[Path]] = {}
    for path in paths:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        groups.setdefault(digest, []).append(path)
    selected = list(groups.items())[:max_frames]

    ocr = None
    if recognize_fn is None:
        ocr = OcrEngine(OcrConfig(
            min_interval=0.0,
            cache_seconds=0.0,
            min_score=0.6,
            max_side=1920,
        ))
        if not ocr.available:
            raise RuntimeError("RapidOCR 不可用，无法执行只读指南页审计")

    started = time.perf_counter()
    rows: list[dict[str, Any]] = []
    invalid: list[dict[str, Any]] = []
    for digest, duplicates in selected:
        path = duplicates[0]
        try:
            frame = read_frame(path)
            before_calls = ocr.stats.calls if ocr is not None else 0
            if recognize_fn is not None:
                hits = list(recognize_fn(frame))
            else:
                hits = ocr.recognize(frame, force=True, preprocess=preprocess)
                if ocr.stats.calls == before_calls:
                    raise RuntimeError("OCR 未执行，拒绝把空结果当作无候选")
            items = _ocr_items(hits)
            result = classify_guide_page(items, min_ocr_score=min_ocr_score)
            rows.append({
                "sha256": digest,
                "paths": [str(item) for item in duplicates],
                "duplicate_count": len(duplicates),
                "width": frame.width,
                "height": frame.height,
                "ocr": items,
                **result,
            })
        except Exception as exc:
            invalid.append({
                "sha256": digest,
                "paths": [str(item) for item in duplicates],
                "error_type": type(exc).__name__,
                "error": str(exc),
            })

    counts = {status: 0 for status in STATUSES}
    candidates: list[dict[str, Any]] = []
    for row in rows:
        counts[row["status"]] += 1
        if row["status"] == "rejected":
            continue
        candidates.append({
            "path": row["paths"][0],
            "paths": row["paths"],
            "sha256": row["sha256"],
            "status": row["status"],
            "confidence": row["confidence"],
            "guide_title_score": row["guide_title_score"],
            "term_scores": row["term_scores"],
            "matched_groups": row["matched_groups"],
            "evidence": row["evidence"],
        })
    candidates.sort(key=lambda item: (
        item["status"] != "strong",
        -item["confidence"],
        item["path"],
    ))

    return {
        "schema_version": 1,
        "mode": "read_only_guide_page_frame_audit",
        "inputs": [str(Path(item).resolve()) for item in inputs],
        "max_frames": max_frames,
        "min_ocr_score": min_ocr_score,
        "preprocess": preprocess,
        "files_seen": len(paths),
        "unique_frames_seen": len(groups),
        "duplicate_frames": len(paths) - len(groups),
        "frames_audited": len(rows),
        "frames": rows,
        "invalid_frames": invalid,
        "counts": counts,
        "candidates": candidates,
        "gate": {
            "has_strong_candidate": counts["strong"] > 0,
            "passed": counts["strong"] > 0,
        },
        "audit_passed": not invalid,
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
        "ocr_calls": ocr.stats.calls if ocr is not None else len(rows),
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
        "model_trained": False,
        "coverage_counted": False,
        "dataset_imported": False,
    }


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    args = parse_args(argv)
    try:
        inputs = args.root or load_source_inputs(args.source_report or [])
        report = audit_frames(
            inputs,
            max_frames=args.max_frames,
            min_ocr_score=args.min_ocr_score,
            preprocess=args.preprocess,
        )
        report["source_reports"] = [
            {
                "path": str(Path(item).expanduser().resolve()),
                "sha256": hashlib.sha256(Path(item).read_bytes()).hexdigest(),
            }
            for item in (args.source_report or [])
        ]
        write_report(Path(args.out).expanduser().resolve(), report)
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({
            "mode": "read_only_guide_page_frame_audit",
            "audit_passed": False,
            "error_type": type(exc).__name__,
            "error": str(exc),
            "game_window_connected": False,
            "input_controller_created": False,
            "keyboard_mouse_input_sent_to_game": False,
            "model_trained": False,
            "coverage_counted": False,
            "dataset_imported": False,
        }, ensure_ascii=False, indent=2))
        return 1

    print(json.dumps({
        "audit_passed": report["audit_passed"],
        "files_seen": report["files_seen"],
        "unique_frames_seen": report["unique_frames_seen"],
        "frames_audited": report["frames_audited"],
        "invalid_frames": len(report["invalid_frames"]),
        "counts": report["counts"],
        "candidate_count": len(report["candidates"]),
        "gate": report["gate"],
        "wall_ms": report["wall_ms"],
        "ocr_calls": report["ocr_calls"],
        "out": str(Path(args.out).expanduser().resolve()),
        "input_controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
        "coverage_counted": False,
    }, ensure_ascii=False, indent=2))
    return 0 if report["audit_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
