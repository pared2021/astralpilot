"""只读审计历史真实帧中的语义候选；不连接游戏或输入设备。"""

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
from scripts.audit_guide_page_frames import load_source_inputs  # noqa: E402
from scripts.audit_missing_target_frames import discover_paths, read_frame  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402
from scripts.verify_real_mode import RealPerceptionRunner, run_real_perception  # noqa: E402

TARGET_LABELS = ("dialog", "light_cone_detail", "daily_reward", "mail", "sign_in")
SEMANTIC_GROUPS: dict[str, tuple[tuple[str, ...], ...]] = {
    "dialog": (
        ("Enter", "旁听"),
        ("自动", "加速"),
    ),
    "light_cone_detail": (
        ("光锥详情", "叠影"),
        ("光锥详情", "消耗材料"),
        ("详情", "叠影", "自动置入"),
    ),
    "daily_reward": (
        ("实训奖励", "确认"),
        ("获得", "确认"),
    ),
    "mail": (
        ("邮件", "一键领取"),
        ("邮件", "全部领取"),
        ("邮件", "已领取"),
        ("邮件", "帕姆"),
        ("邮件", "系统"),
    ),
    "sign_in": (
        ("每日签到",),
        ("签到", "已签到"),
    ),
}
STATUSES = ("strong", "semantic_only", "rejected")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="只读审计历史真实帧中的语义候选；不连接游戏或输入设备")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--root", nargs="+", help="真实截图文件或目录")
    source.add_argument("--source-report", action="append",
                        help="历史只读审计报告；可重复，从其 inputs 字段读取根路径")
    parser.add_argument("--out", required=True, help="审计报告 JSON 路径")
    parser.add_argument("--label", nargs="+", choices=TARGET_LABELS, default=list(TARGET_LABELS))
    parser.add_argument("--max-frames", type=int, default=200)
    parser.add_argument("--min-confidence", type=float, default=0.45)
    parser.add_argument("--min-ocr-score", type=float, default=0.8)
    parser.add_argument("--nn-device", choices=("auto", "cuda", "cpu"), default="auto")
    parser.add_argument("--reuse-engine", action="store_true", help="批次内复用感知引擎与状态估计器")
    args = parser.parse_args(argv)
    if args.max_frames < 1:
        parser.error("--max-frames 必须为正整数")
    if not 0 <= args.min_confidence <= 1:
        parser.error("--min-confidence 必须在 0 到 1 之间")
    if not 0 <= args.min_ocr_score <= 1:
        parser.error("--min-ocr-score 必须在 0 到 1 之间")
    return args


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", str(text or ""))


def classify_label(
    label: str,
    perception: dict[str, Any],
    *,
    min_confidence: float = 0.45,
    min_ocr_score: float = 0.8,
) -> dict[str, Any]:
    if label not in SEMANTIC_GROUPS:
        raise ValueError(f"不支持的标签: {label}")
    if not 0 <= min_confidence <= 1 or not 0 <= min_ocr_score <= 1:
        raise ValueError("置信度阈值必须位于 [0, 1]")
    items = [
        {
            "text": str(item.get("text") or ""),
            "score": round(float(item.get("score") or 0.0), 5),
            "rect": list(item.get("rect") or []),
        }
        for item in (perception.get("ocr") or [])
        if isinstance(item, dict)
    ]
    eligible = [item for item in items if item["score"] >= min_ocr_score]
    texts = [_normalize(item["text"]) for item in eligible]
    matched: list[str] = []
    for group in SEMANTIC_GROUPS[label]:
        if all(any(text == _normalize(term) for text in texts) for term in group):
            matched.append("+".join(group))
    screen_id = str(perception.get("screen_id") or "")
    known = perception.get("known") is True
    confidence = float(perception.get("confidence") or 0.0)
    semantic = bool(matched)
    strong = bool(
        semantic
        and screen_id == label
        and known
        and confidence >= min_confidence
    )
    if strong:
        status = "strong"
        reason = "semantic+fusion"
    elif semantic:
        status = "semantic_only"
        reason = "semantic_without_strong_fusion"
    elif screen_id == label and known and confidence >= min_confidence:
        status = "rejected"
        reason = "fusion_without_semantic"
    else:
        status = "rejected"
        reason = "no_semantic_or_strong_fusion"
    return {
        "status": status,
        "reason": reason,
        "semantic_match": semantic,
        "matched_groups": matched,
        "ocr_texts": [item["text"] for item in eligible],
        "ocr_evidence": [
            item for item in eligible
            if any(
                _normalize(item["text"]) == _normalize(term)
                for group in SEMANTIC_GROUPS[label]
                for term in group
            )
        ],
        "screen_id": screen_id,
        "known": known,
        "confidence": round(confidence, 5),
    }


def audit_frames(
    inputs: Sequence[str | Path],
    *,
    labels: list[str] | tuple[str, ...] = ("dialog", "light_cone_detail"),
    max_frames: int = 200,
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
    perceive_fn = perceive_fn or run_real_perception
    paths = discover_paths(list(inputs))
    groups: dict[str, list[Path]] = {}
    for path in paths:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        groups.setdefault(digest, []).append(path)
    selected = list(groups.items())[:max_frames]
    started = time.perf_counter()
    rows: list[dict[str, Any]] = []
    invalid: list[dict[str, Any]] = []
    for digest, duplicates in selected:
        path = duplicates[0]
        try:
            frame = read_frame(path)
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
                "ocr": perception.get("ocr") or [],
                "perception_wall_ms": perception.get("wall_ms"),
                "labels": results,
            })
        except Exception as exc:  # noqa: BLE001
            invalid.append({
                "sha256": digest,
                "paths": [str(item) for item in duplicates],
                "error_type": type(exc).__name__,
                "error": str(exc),
            })
    counts = {
        label: {status: 0 for status in STATUSES}
        for label in selected_labels
    }
    candidates: dict[str, list[dict[str, Any]]] = {
        label: [] for label in selected_labels
    }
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
                    "matched_groups": result["matched_groups"],
                    "screen_id": result["screen_id"],
                    "known": result["known"],
                })
    for items in candidates.values():
        items.sort(key=lambda item: (
            item["status"] != "strong",
            -item["confidence"],
            item["path"],
        ))
    passed = all(counts[label]["strong"] > 0 for label in selected_labels)
    return {
        "schema_version": 1,
        "mode": "read_only_dialog_lightcone_frame_audit",
        "inputs": [str(Path(item).resolve()) for item in inputs],
        "labels": list(selected_labels),
        "max_frames": max_frames,
        "min_confidence": min_confidence,
        "min_ocr_score": min_ocr_score,
        "semantic_groups": {
            label: ["+".join(group) for group in SEMANTIC_GROUPS[label]]
            for label in selected_labels
        },
        "files_seen": len(paths),
        "unique_frames_seen": len(groups),
        "duplicate_frames": len(paths) - len(groups),
        "frames_audited": len(rows),
        "frames": rows,
        "invalid_frames": invalid,
        "counts": counts,
        "candidates": candidates,
        "gate": {
            "all_targets_have_strong_candidate": passed,
            "passed": passed,
        },
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "coverage_counted": False,
        "dataset_imported": False,
    }


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    args = parse_args(argv)
    try:
        inputs = args.root or load_source_inputs(args.source_report)
        perceive_fn = None
        if args.reuse_engine:
            runner = RealPerceptionRunner("assets/templates", args.nn_device)

            def perceive_frame(frame, _assets_root, _device):
                return runner.perceive(frame)

            perceive_fn = perceive_frame
        report = audit_frames(
            inputs,
            labels=args.label,
            max_frames=args.max_frames,
            min_confidence=args.min_confidence,
            min_ocr_score=args.min_ocr_score,
            nn_device=args.nn_device,
            perceive_fn=perceive_fn,
        )
        report["source_reports"] = [
            str(Path(item).resolve()) for item in (args.source_report or [])
        ]
        report["reuse_engine"] = args.reuse_engine
        report["game_window_connected"] = False
        report["input_controller_created"] = False
        report["keyboard_mouse_input_sent"] = False
        report["coverage_counted"] = False
        report["dataset_imported"] = False
        write_report(Path(args.out).resolve(), report)
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({
            "mode": "read_only_dialog_lightcone_frame_audit",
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
        "duplicate_frames": report["duplicate_frames"],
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
