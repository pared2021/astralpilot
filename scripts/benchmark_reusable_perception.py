"""对照逐帧新建感知引擎与批次复用引擎的真实截图输出和耗时。"""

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

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.core.types import Frame  # noqa: E402
from scripts.audit_missing_target_frames import discover_paths, read_frame  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402
from scripts.verify_real_mode import RealPerceptionRunner, run_real_perception  # noqa: E402


COMPARE_FIELDS = (
    "primary", "screen_id", "known", "confidence", "reason", "sources", "candidates", "ocr",
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="逐帧新建与复用真实感知引擎对照；只读")
    parser.add_argument("--root", nargs="+", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--max-frames", type=int, default=12)
    parser.add_argument("--nn-device", choices=("auto", "cuda", "cpu"), default="auto")
    args = parser.parse_args(argv)
    if args.max_frames < 1:
        parser.error("--max-frames 必须为正整数")
    return args


def _select_frames(inputs: list[str | Path], max_frames: int) -> list[tuple[str, Frame]]:
    groups: dict[str, Path] = {}
    for path in discover_paths(inputs):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        groups.setdefault(digest, path)
    selected = list(groups.items())[:max_frames]
    if not selected:
        raise ValueError("没有可对照的真实帧")
    return [(digest, read_frame(path)) for digest, path in selected]


def benchmark(
    inputs: list[str | Path],
    *,
    max_frames: int = 12,
    assets_root: str = "assets/templates",
    nn_device: str = "auto",
    baseline_fn: Callable[[Frame, str, str], dict[str, Any]] | None = None,
    runner_type: type[RealPerceptionRunner] | None = None,
) -> dict[str, Any]:
    if max_frames < 1:
        raise ValueError("max_frames 必须为正整数")
    baseline_fn = baseline_fn or run_real_perception
    runner_type = runner_type or RealPerceptionRunner
    frames = _select_frames(inputs, max_frames)

    started = time.perf_counter()
    baseline_results = [
        baseline_fn(frame, assets_root, nn_device) for _, frame in frames
    ]
    baseline_wall_ms = (time.perf_counter() - started) * 1000

    started = time.perf_counter()
    runner = runner_type(assets_root, nn_device)
    reused_results = [runner.perceive(frame) for _, frame in frames]
    reused_wall_ms = (time.perf_counter() - started) * 1000

    mismatches: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    for (digest, frame), baseline, reused in zip(
        frames, baseline_results, reused_results, strict=True,
    ):
        frame_mismatches = [
            field for field in COMPARE_FIELDS if baseline.get(field) != reused.get(field)
        ]
        for field in frame_mismatches:
            mismatches.append({
                "sha256": digest,
                "path": frame.source,
                "field": field,
                "baseline": baseline.get(field),
                "reused": reused.get(field),
            })
        rows.append({
            "sha256": digest,
            "path": frame.source,
            "screen_id": reused.get("screen_id"),
            "known": reused.get("known"),
            "confidence": reused.get("confidence"),
            "mismatch_fields": frame_mismatches,
        })
    return {
        "schema_version": 1,
        "mode": "read_only_reusable_perception_benchmark",
        "inputs": [str(Path(item).resolve()) for item in inputs],
        "max_frames": max_frames,
        "frames_compared": len(frames),
        "baseline_wall_ms": round(baseline_wall_ms, 3),
        "reused_wall_ms": round(reused_wall_ms, 3),
        "speedup_ratio": round(baseline_wall_ms / reused_wall_ms, 4),
        "wall_reduction_percent": round((1 - reused_wall_ms / baseline_wall_ms) * 100, 2),
        "mismatch_count": len(mismatches),
        "mismatches": mismatches,
        "frames": rows,
        "passed": not mismatches,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    }


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    args = parse_args(argv)
    try:
        report = benchmark(
            args.root,
            max_frames=args.max_frames,
            nn_device=args.nn_device,
        )
        write_report(Path(args.out).resolve(), report)
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({
            "mode": "read_only_reusable_perception_benchmark",
            "passed": False,
            "error_type": type(exc).__name__,
            "error": str(exc),
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
        }, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps({
        key: report[key] for key in (
            "frames_compared", "baseline_wall_ms", "reused_wall_ms", "speedup_ratio",
            "wall_reduction_percent", "mismatch_count", "passed", "input_controller_created",
            "keyboard_mouse_input_sent",
        )
    }, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
