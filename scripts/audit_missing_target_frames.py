"""只读审计历史真实截图中的缺失目标候选；不连接游戏或输入设备。"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.core.types import Frame  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402
from scripts.capture_real_target import _semantic_match  # noqa: E402
from scripts.verify_real_mode import RealPerceptionRunner, run_real_perception  # noqa: E402


TARGET_LABELS = ("login", "main_menu", "daily_training", "mail")
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}
EXCLUDED_PATH_PARTS = {
    "base", "corpus", "corpus_final", "dataset", "dataset_final", "fixtures",
    "imported", "mock", "mockgame", "rejected_misclassified", "screenshots",
}
EXCLUDED_STEM_TOKENS = (
    "annotated", "compare", "contact", "crop", "diagnostic", "grid",
    "in_progress", "matched", "page", "perception", "region", "window",
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="审计历史真实截图中的缺失目标候选；只读")
    parser.add_argument("--root", nargs="+", required=True, help="真实截图文件或目录")
    parser.add_argument("--out", required=True, help="审计报告 JSON 路径")
    parser.add_argument("--label", nargs="+", choices=TARGET_LABELS, default=list(TARGET_LABELS))
    parser.add_argument("--max-frames", type=int, default=80)
    parser.add_argument("--min-confidence", type=float, default=0.45)
    parser.add_argument("--nn-device", choices=("auto", "cuda", "cpu"), default="auto")
    parser.add_argument("--reuse-engine", action="store_true", help="批次内复用感知引擎与状态估计器")
    args = parser.parse_args(argv)
    if args.max_frames < 1:
        parser.error("--max-frames 必须为正整数")
    if not 0 <= args.min_confidence <= 1:
        parser.error("--min-confidence 必须在 0 到 1 之间")
    return args


def _excluded(path: Path) -> bool:
    if any(part.lower() in EXCLUDED_PATH_PARTS for part in path.parts):
        return True
    stem = path.stem.lower()
    return any(token in stem for token in EXCLUDED_STEM_TOKENS)


def _eligible_size(path: Path) -> bool:
    image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        return True
    height, width = image.shape[:2]
    return width >= 960 and height >= 540 and abs(width / height - 16 / 9) <= 0.002


def discover_paths(inputs: list[str | Path]) -> list[Path]:
    paths: list[Path] = []
    seen: set[Path] = set()
    for item in inputs:
        source = Path(item).resolve()
        if source.is_file():
            candidates = [source]
        elif source.is_dir():
            candidates = sorted(source.rglob("*"))
        else:
            raise FileNotFoundError(f"输入路径不存在: {source}")
        for candidate in candidates:
            if not candidate.is_file() or candidate.suffix.lower() not in IMAGE_SUFFIXES:
                continue
            resolved = candidate.resolve()
            if resolved in seen or _excluded(resolved) or not _eligible_size(resolved):
                continue
            seen.add(resolved)
            paths.append(resolved)
    if not paths:
        raise ValueError("没有匹配到可审计的真实全帧截图")
    return paths


def read_frame(path: Path) -> Frame:
    image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"截图无法解码: {path}")
    height, width = image.shape[:2]
    if width < 960 or height < 540:
        raise ValueError(f"截图分辨率过小: {width}x{height}: {path}")
    if abs(width / height - 16 / 9) > 0.002:
        raise ValueError(f"截图不是 16:9 全帧: {width}x{height}: {path}")
    return Frame(image=image, seq=0, source=str(path))


def _label_result(
    label: str,
    perception: dict[str, Any],
    min_confidence: float,
) -> dict[str, Any]:
    matched, texts, keywords = _semantic_match(label, perception.get("ocr"))
    screen_id = str(perception.get("screen_id") or "")
    known = perception.get("known") is True
    confidence = float(perception.get("confidence") or 0.0)
    strong = bool(matched and known and confidence >= min_confidence and screen_id == label)
    status = "strong" if strong else "semantic_only" if matched else "rejected"
    return {
        "status": status,
        "semantic_match": matched,
        "matched_keywords": keywords,
        "ocr_texts": texts,
        "screen_id": screen_id,
        "known": known,
        "confidence": confidence,
    }


def audit_frames(
    inputs: list[str | Path],
    *,
    labels: list[str] | tuple[str, ...] = TARGET_LABELS,
    max_frames: int = 80,
    min_confidence: float = 0.45,
    assets_root: str = "assets/templates",
    nn_device: str = "auto",
    perceive_fn: Callable[[Frame, str, str], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    selected_labels = tuple(dict.fromkeys(labels))
    if not selected_labels or any(label not in TARGET_LABELS for label in selected_labels):
        raise ValueError("labels 只能包含 login/main_menu/daily_training/mail")
    if max_frames < 1:
        raise ValueError("max_frames 必须为正整数")
    if not 0 <= min_confidence <= 1:
        raise ValueError("min_confidence 必须在 0 到 1 之间")
    perceive_fn = perceive_fn or run_real_perception
    paths = discover_paths(inputs)
    groups: dict[str, list[Path]] = {}
    for path in paths:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        groups.setdefault(digest, []).append(path)
    selected = list(groups.items())[:max_frames]
    started = time.perf_counter()
    rows: list[dict[str, Any]] = []
    invalid: list[dict[str, str]] = []
    for digest, duplicates in selected:
        path = duplicates[0]
        try:
            frame = read_frame(path)
            perception = perceive_fn(frame, assets_root, nn_device)
            results = {
                label: _label_result(label, perception, min_confidence)
                for label in selected_labels
            }
            rows.append({
                "sha256": digest,
                "paths": [str(item) for item in duplicates],
                "duplicate_count": len(duplicates),
                "width": frame.width,
                "height": frame.height,
                "primary": perception.get("primary"),
                "screen_id": perception.get("screen_id"),
                "known": bool(perception.get("known")),
                "confidence": float(perception.get("confidence") or 0.0),
                "reason": perception.get("reason"),
                "sources": perception.get("sources"),
                "nn": perception.get("nn"),
                "templates": (perception.get("templates") or [])[:8],
                "perception_wall_ms": perception.get("wall_ms"),
                "labels": results,
            })
        except Exception as exc:
            invalid.append({
                "sha256": digest,
                "paths": [str(item) for item in duplicates],
                "error_type": type(exc).__name__,
                "error": str(exc),
            })
    counts = {
        label: {status: 0 for status in ("strong", "semantic_only", "rejected")}
        for label in selected_labels
    }
    candidates: dict[str, list[dict[str, Any]]] = {label: [] for label in selected_labels}
    for row in rows:
        for label in selected_labels:
            result = row["labels"][label]
            counts[label][result["status"]] += 1
            if result["status"] != "rejected":
                candidates[label].append({
                    "path": row["paths"][0],
                    "sha256": row["sha256"],
                    "status": result["status"],
                    "confidence": result["confidence"],
                    "matched_keywords": result["matched_keywords"],
                    "screen_id": result["screen_id"],
                    "known": result["known"],
                })
    for items in candidates.values():
        items.sort(key=lambda item: (item["status"] != "strong", -item["confidence"], item["path"]))
    return {
        "schema_version": 1,
        "mode": "read_only_missing_target_frame_audit",
        "inputs": [str(Path(item).resolve()) for item in inputs],
        "labels": list(selected_labels),
        "max_frames": max_frames,
        "min_confidence": min_confidence,
        "files_seen": len(paths),
        "unique_frames_seen": len(groups),
        "duplicate_frames": len(paths) - len(groups),
        "frames_audited": len(rows),
        "frames": rows,
        "invalid_frames": invalid,
        "counts": counts,
        "candidates": candidates,
        "gate": {
            "all_targets_have_strong_candidate": all(
                counts[label]["strong"] > 0 for label in selected_labels
            ),
            "passed": all(counts[label]["strong"] > 0 for label in selected_labels),
        },
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    }


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    args = parse_args(argv)
    try:
        perceive_fn = None
        if args.reuse_engine:
            runner = RealPerceptionRunner("assets/templates", args.nn_device)

            def perceive_frame(frame, _assets_root, _device):
                return runner.perceive(frame)

            perceive_fn = perceive_frame
        report = audit_frames(
            args.root,
            labels=args.label,
            max_frames=args.max_frames,
            min_confidence=args.min_confidence,
            nn_device=args.nn_device,
            perceive_fn=perceive_fn,
        )
        report["reuse_engine"] = args.reuse_engine
        write_report(Path(args.out).resolve(), report)
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({
            "mode": "read_only_missing_target_frame_audit",
            "passed": False,
            "error_type": type(exc).__name__,
            "error": str(exc),
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
        }, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps({
        "files_seen": report["files_seen"],
        "unique_frames_seen": report["unique_frames_seen"],
        "frames_audited": report["frames_audited"],
        "invalid_frames": len(report["invalid_frames"]),
        "counts": report["counts"],
        "candidate_counts": {
            label: len(items) for label, items in report["candidates"].items()
        },
        "gate": report["gate"],
        "wall_ms": report["wall_ms"],
        "reuse_engine": report["reuse_engine"],
        "out": str(Path(args.out).resolve()),
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    }, ensure_ascii=False, indent=2))
    return 0 if not report["invalid_frames"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
