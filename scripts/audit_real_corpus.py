from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import traceback
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from astralpilot.core.config import resolve  # noqa: E402
from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.core.types import Frame  # noqa: E402
from scripts.verify_real_mode import run_real_perception  # noqa: E402


def discover_paths(inputs: list[Path], pattern: str) -> list[Path]:
    paths: set[Path] = set()
    for item in inputs:
        path = resolve(item)
        if path.is_file():
            paths.add(path)
        elif path.is_dir():
            paths.update(candidate.resolve() for candidate in path.glob(pattern) if candidate.is_file())
        else:
            raise FileNotFoundError(f"输入路径不存在: {path}")
    if not paths:
        raise ValueError(f"没有匹配到截图: inputs={inputs} pattern={pattern}")
    return sorted(paths)


def read_frame(path: Path, seq: int) -> Frame:
    image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"截图无法解码: {path}")
    height, width = image.shape[:2]
    if abs(width / height - 16 / 9) > 1e-6:
        raise ValueError(f"截图必须为 16:9，实际为 {width}x{height}: {path}")
    return Frame(image=image, seq=seq, source=str(path))


def classify(perception: dict[str, Any]) -> str:
    template_ids = {str(hit.get("template_id", "")) for hit in perception.get("templates", [])}
    if perception.get("primary") == "battle" or any(
        template_id.startswith("real/battle/") for template_id in template_ids
    ):
        return "battle"
    if perception.get("known") and perception.get("primary") not in (None, "", "unknown"):
        return "non_battle_candidate"
    return "unknown"


def audit_corpus(
    inputs: list[Path],
    pattern: str = "**/before.png",
    min_non_battle: int = 1,
    assets_root: str = "assets/templates",
    nn_device: str = "cpu",
) -> dict[str, Any]:
    if isinstance(min_non_battle, bool) or min_non_battle < 0:
        raise ValueError("min_non_battle 必须为非负整数")
    paths = discover_paths(inputs, pattern)
    groups: dict[str, list[Path]] = {}
    for path in paths:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        groups.setdefault(digest, []).append(path)

    started = time.perf_counter()
    rows: list[dict[str, Any]] = []
    invalid: list[dict[str, str]] = []
    for seq, (digest, duplicates) in enumerate(sorted(groups.items()), start=1):
        path = duplicates[0]
        try:
            frame = read_frame(path, seq)
        except Exception as exc:
            invalid.append({"path": str(path), "error": f"{type(exc).__name__}: {exc}"})
            continue
        perception = run_real_perception(frame, assets_root, nn_device)
        rows.append({
            "sha256": digest,
            "paths": [str(item) for item in duplicates],
            "duplicate_count": len(duplicates),
            "width": frame.width,
            "height": frame.height,
            "category": classify(perception),
            "primary": perception.get("primary"),
            "known": bool(perception.get("known")),
            "confidence": perception.get("confidence"),
            "sources": perception.get("sources"),
            "templates": perception.get("templates"),
            "nn": perception.get("nn"),
            "perception_wall_ms": perception.get("wall_ms"),
        })

    counts = {
        category: sum(row["category"] == category for row in rows)
        for category in ("battle", "non_battle_candidate", "unknown")
    }
    passed = counts["non_battle_candidate"] >= min_non_battle and not invalid
    return {
        "inputs": [str(resolve(item)) for item in inputs],
        "pattern": pattern,
        "files_seen": len(paths),
        "unique_frames": len(groups),
        "duplicate_frames": len(paths) - len(groups),
        "counts": counts,
        "invalid_frames": invalid,
        "gate": {
            "min_non_battle_candidates": min_non_battle,
            "passed": passed,
        },
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
        "frames": rows,
        "input_controller_created": False,
        "game_window_connected": False,
    }


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="离线审计真实截图语料；不连接游戏或输入设备")
    parser.add_argument("--data", nargs="+", required=True, help="截图文件或目录")
    parser.add_argument("--pattern", default="**/before.png", help="目录下的截图匹配模式")
    parser.add_argument("--min-non-battle", type=int, default=1, help="非 battle 候选帧门禁")
    parser.add_argument("--assets-root", default="assets/templates")
    parser.add_argument("--nn-device", choices=("auto", "cuda", "cpu"), default="cpu")
    parser.add_argument("--out", required=True, help="JSON 报告路径")
    args = parser.parse_args(argv)
    if args.min_non_battle < 0:
        parser.error("--min-non-battle 必须为非负整数")
    try:
        report = audit_corpus(
            [resolve(item) for item in args.data],
            pattern=args.pattern,
            min_non_battle=args.min_non_battle,
            assets_root=args.assets_root,
            nn_device=args.nn_device,
        )
        output = resolve(args.out)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        print(f"REPORT {output}")
        return 0 if report["gate"]["passed"] else 1
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
