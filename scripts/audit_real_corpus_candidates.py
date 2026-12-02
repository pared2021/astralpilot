"""批量审计真实 corpus manifest 中的语义候选；不连接游戏、不导入、不训练。"""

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

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.core.types import Frame  # noqa: E402
from scripts.audit_dialog_lightcone_frames import TARGET_LABELS, classify_label  # noqa: E402
from scripts.audit_missing_target_frames import read_frame  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402
from scripts.verify_real_mode import RealPerceptionRunner, run_real_perception  # noqa: E402

DEFAULT_LABELS = ("daily_reward", "mail", "sign_in")
EXCLUDED_MANIFEST_PARTS = {"rejected_misclassified", "mock", "mockgame", "fixtures"}
STATUSES = ("strong", "semantic_only", "rejected")
SAFETY_FALSE_FIELDS = (
    "input_controller_created",
    "keyboard_mouse_input_sent",
    "model_trained",
    "coverage_counted",
    "dataset_imported",
)


def discover_manifests(root: str | Path) -> list[Path]:
    root = Path(root).expanduser().resolve()
    if not root.exists():
        raise FileNotFoundError(f"语料根目录不存在：{root}")
    return sorted(root.rglob("corpus/manifest.json"))


def _manifest_excluded(path: Path) -> bool:
    return any(part.lower() in EXCLUDED_MANIFEST_PARTS for part in path.parts)


def _is_fixture(record: dict[str, Any]) -> bool:
    source_kind = str(record.get("source_kind") or "").strip().lower()
    note = str(record.get("note") or "").strip().lower()
    return (
        source_kind == "fixture"
        or "mock" in note
        or "fixture" in note
        or "test-only" in note
        or "not user human confirmation" in note
    )


def _validate_record(
    manifest_path: Path,
    index: int,
    record: dict[str, Any],
) -> tuple[dict[str, Any] | None, str | None]:
    if any(key in record and record.get(key) is not False for key in SAFETY_FALSE_FIELDS):
        return None, "unsafe_behavior_flag"
    raw_path = record.get("path")
    if not raw_path:
        return None, "missing_frame_path"
    path = Path(str(raw_path)).expanduser().resolve()
    if path.is_symlink() or not path.is_file():
        return None, "missing_frame"
    if not path.is_relative_to(manifest_path.parent.resolve()):
        return None, "frame_outside_manifest"
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    expected = str(record.get("sha256") or "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", expected) or digest != expected:
        return None, "sha256_mismatch"
    image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        return None, "decode_failed"
    height, width = image.shape[:2]
    if width < 960 or height < 540 or width * 9 != height * 16:
        return None, "invalid_frame_size"
    if [record.get("width"), record.get("height")] != [width, height]:
        return None, "dimension_mismatch"
    return {
        "manifest": str(manifest_path),
        "manifest_index": index,
        "path": str(path),
        "sha256": digest,
        "label": str(record.get("label") or ""),
        "source_kind": str(record.get("source_kind") or ""),
        "note": str(record.get("note") or ""),
        "width": width,
        "height": height,
    }, None


def audit_corpus_manifests(
    manifest_paths: Sequence[str | Path],
    *,
    labels: Sequence[str] = DEFAULT_LABELS,
    max_frames: int = 100,
    min_confidence: float = 0.45,
    min_ocr_score: float = 0.8,
    assets_root: str = "assets/templates",
    nn_device: str = "auto",
    perceive_fn: Callable[[Frame, str, str], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    selected_labels = tuple(dict.fromkeys(labels))
    if not selected_labels or any(label not in TARGET_LABELS for label in selected_labels):
        raise ValueError("labels 只能包含已注册的审计标签")
    if max_frames < 1:
        raise ValueError("max_frames 必须为正整数")
    if not 0 <= min_confidence <= 1 or not 0 <= min_ocr_score <= 1:
        raise ValueError("置信度阈值必须位于 [0, 1]")

    entries: dict[str, dict[str, Any]] = {}
    invalid: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    manifest_rows: list[dict[str, Any]] = []
    excluded_manifests: list[str] = []
    fixture_frames = 0
    duplicates = 0
    for raw_manifest in manifest_paths:
        manifest = Path(raw_manifest)
        if _manifest_excluded(manifest):
            excluded_manifests.append(str(manifest))
            continue
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("schema_version") != 1:
                raise ValueError("manifest schema_version 必须为 1")
            records = data.get("frames")
            if not isinstance(records, list):
                raise ValueError("manifest 必须包含 frames 列表")
        except Exception as exc:  # noqa: BLE001 - 坏 manifest 进入报告
            errors.append({"manifest": str(manifest), "error_type": type(exc).__name__, "error": str(exc)})
            continue
        real_records = 0
        for index, record in enumerate(records):
            if not isinstance(record, dict):
                invalid.append({"manifest": str(manifest), "index": index, "reason": "record_not_object"})
                continue
            if _is_fixture(record):
                fixture_frames += 1
                continue
            real_records += 1
            validated, reason = _validate_record(manifest, index, record)
            if validated is None:
                invalid.append({
                    "manifest": str(manifest),
                    "index": index,
                    "sha256": record.get("sha256"),
                    "reason": reason,
                })
                continue
            digest = validated["sha256"]
            if digest in entries:
                duplicates += 1
                continue
            entries[digest] = validated
        manifest_rows.append({
            "manifest": str(manifest),
            "frames": len(records),
            "real_records": real_records,
        })

    perceive_fn = perceive_fn or run_real_perception
    selected = list(entries.values())[:max_frames]
    started = time.perf_counter()
    rows: list[dict[str, Any]] = []
    for entry in selected:
        try:
            frame = read_frame(Path(entry["path"]))
            perception = perceive_fn(frame, assets_root, nn_device)
            results = {
                label: classify_label(
                    label,
                    perception,
                    min_confidence=min_confidence,
                    min_ocr_score=min_ocr_score,
                )
                for label in selected_labels
            }
            rows.append({
                **entry,
                "primary": perception.get("primary"),
                "screen_id": perception.get("screen_id"),
                "known": bool(perception.get("known")),
                "confidence": float(perception.get("confidence") or 0.0),
                "reason": perception.get("reason"),
                "sources": perception.get("sources"),
                "nn": perception.get("nn"),
                "templates": (perception.get("templates") or [])[:8],
                "ocr": perception.get("ocr") or [],
                "perception_wall_ms": perception.get("wall_ms"),
                "labels": results,
            })
        except Exception as exc:  # noqa: BLE001 - 坏帧进入报告
            invalid.append({
                "manifest": entry["manifest"],
                "index": entry["manifest_index"],
                "sha256": entry["sha256"],
                "reason": "perception_failed",
                "error_type": type(exc).__name__,
                "error": str(exc),
            })

    counts = {label: {status: 0 for status in STATUSES} for label in selected_labels}
    candidates: dict[str, list[dict[str, Any]]] = {label: [] for label in selected_labels}
    for row in rows:
        for label in selected_labels:
            result = row["labels"][label]
            counts[label][result["status"]] += 1
            if result["status"] != "rejected":
                candidates[label].append({
                    "manifest": row["manifest"],
                    "manifest_index": row["manifest_index"],
                    "path": row["path"],
                    "sha256": row["sha256"],
                    "source_kind": row["source_kind"],
                    "status": result["status"],
                    "confidence": result["confidence"],
                    "matched_groups": result["matched_groups"],
                    "screen_id": result["screen_id"],
                    "known": result["known"],
                })
    for items in candidates.values():
        items.sort(key=lambda item: (item["status"] != "strong", -item["confidence"], item["path"]))
    passed = (
        not errors
        and not invalid
        and all(counts[label]["strong"] > 0 for label in selected_labels)
    )
    return {
        "schema_version": 1,
        "mode": "read_only_real_corpus_candidate_audit",
        "source_kind": "real_offline_corpus",
        "labels": list(selected_labels),
        "min_confidence": min_confidence,
        "min_ocr_score": min_ocr_score,
        "manifests": manifest_rows,
        "excluded_manifests": excluded_manifests,
        "manifest_errors": errors,
        "real_frames_seen": len(entries),
        "fixture_frames_excluded": fixture_frames,
        "duplicate_frames": duplicates,
        "frames_audited": len(rows),
        "frames": rows,
        "invalid_frames": invalid,
        "counts": counts,
        "candidates": candidates,
        "gate": {
            "all_targets_have_strong_candidate": all(
                counts[label]["strong"] > 0 for label in selected_labels
            ),
            "passed": passed,
        },
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "coverage_counted": False,
        "dataset_imported": False,
        "model_trained": False,
    }


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="批量审计真实 corpus manifest 中的语义候选；只读")
    parser.add_argument("--root", default="data/reports", help="语料报告根目录")
    parser.add_argument("--manifest", action="append", default=[], help="显式 corpus manifest，可重复")
    parser.add_argument("--out", required=True, help="审计报告 JSON 路径")
    parser.add_argument("--label", nargs="+", choices=TARGET_LABELS, default=list(DEFAULT_LABELS))
    parser.add_argument("--max-frames", type=int, default=100)
    parser.add_argument("--min-confidence", type=float, default=0.45)
    parser.add_argument("--min-ocr-score", type=float, default=0.8)
    parser.add_argument("--nn-device", choices=("auto", "cuda", "cpu"), default="auto")
    parser.add_argument("--reuse-engine", action="store_true")
    parser.add_argument("--fail-on-missing", action="store_true")
    args = parser.parse_args(argv)
    try:
        manifests = args.manifest or discover_manifests(args.root)
        if not manifests:
            raise ValueError("没有发现 corpus manifest")
        runner = RealPerceptionRunner("assets/templates", args.nn_device) if args.reuse_engine else None

        def perceive(frame: Frame, assets_root: str, device: str) -> dict[str, Any]:
            if runner is not None:
                return runner.perceive(frame)
            return run_real_perception(frame, assets_root, device)

        report = audit_corpus_manifests(
            manifests,
            labels=args.label,
            max_frames=args.max_frames,
            min_confidence=args.min_confidence,
            min_ocr_score=args.min_ocr_score,
            nn_device=args.nn_device,
            perceive_fn=perceive,
        )
        write_report(Path(args.out).resolve(), report)
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({
            "mode": "read_only_real_corpus_candidate_audit",
            "passed": False,
            "error_type": type(exc).__name__,
            "error": str(exc),
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
        }, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps({
        "manifests": len(report["manifests"]),
        "excluded_manifests": len(report["excluded_manifests"]),
        "real_frames_seen": report["real_frames_seen"],
        "fixture_frames_excluded": report["fixture_frames_excluded"],
        "duplicate_frames": report["duplicate_frames"],
        "frames_audited": report["frames_audited"],
        "invalid_frames": len(report["invalid_frames"]),
        "counts": report["counts"],
        "candidate_counts": {label: len(items) for label, items in report["candidates"].items()},
        "gate": report["gate"],
        "wall_ms": report["wall_ms"],
        "out": str(Path(args.out).resolve()),
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    }, ensure_ascii=False, indent=2))
    if report["manifest_errors"] or report["invalid_frames"]:
        return 1
    return 1 if args.fail_on_missing and not report["gate"]["passed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
