"""只读回放真实任务页分类帧；不连接游戏、不发送输入。"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import traceback
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from astralpilot.core.config import ASSETS_DIR  # noqa: E402
from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.core.types import Frame, Perception, Rect  # noqa: E402
from astralpilot.perception.assets import AssetStore  # noqa: E402
from astralpilot.perception.matcher import MatcherConfig, TemplateMatcher  # noqa: E402
from astralpilot.perception.ocr import OcrConfig, OcrEngine  # noqa: E402
from astralpilot.perception.task_menu import CATEGORIES, classify_task_menu  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402

TITLE_ROI = Rect(20, 20, 700, 120)


def _load_frame(path: Path, seq: int) -> Frame:
    image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.size == 0:
        raise ValueError(f"无法解码图片: {path}")
    return Frame(image=image, seq=seq, source="offline_real")


def _parse_frame(value: str) -> tuple[str, Path]:
    name, separator, raw_path = value.partition("=")
    if not separator or not name.strip() or not raw_path.strip():
        raise ValueError("--frame 必须使用 name=path 格式")
    category_id = name.strip()
    if category_id not in CATEGORIES:
        raise ValueError(f"未知分类: {category_id}")
    return category_id, Path(raw_path.strip()).expanduser().resolve()


def verify(frames: list[str], out_report_path: str | Path) -> dict[str, Any]:
    store = AssetStore(root=ASSETS_DIR / "templates", namespaces=("real",))
    store.load_index(force=True)
    template_ids = [meta["template_id"] for meta in CATEGORIES.values() if meta["template_id"]]
    matcher = TemplateMatcher(store, MatcherConfig(default_threshold=0.70, use_pyramid=True))
    ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
    results: list[dict[str, Any]] = []
    for seq, value in enumerate(frames, 1):
        expected, path = _parse_frame(value)
        frame = _load_frame(path, seq)
        perception = Perception(
            frame=frame,
            templates=matcher.match_many(frame, template_ids),
            texts=ocr.recognize(frame, [TITLE_ROI], force=True),
        )
        classification = classify_task_menu(perception)
        results.append({
            "expected": expected,
            "path": str(path),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "matches_expected": classification["known"] and classification["category"] == expected,
            **classification,
        })
    passed = bool(results) and all(item["matches_expected"] for item in results)
    report = {
        "schema_version": 1,
        "mode": "offline_real_task_menu_categories",
        "passed": passed,
        "frames": results,
        "real_game_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
        "model_trained": False,
        "coverage_counted": False,
        "dataset_imported": False,
    }
    write_report(Path(out_report_path).expanduser().resolve(), report)
    return report


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="只读验证真实任务页五类识别")
    parser.add_argument("--frame", action="append", required=True, help="name=path，可重复")
    parser.add_argument("--out-report", required=True)
    args = parser.parse_args(argv)
    try:
        report = verify(args.frame, args.out_report)
        print(json.dumps({
            "passed": report["passed"],
            "frames": [
                {
                    "expected": item["expected"],
                    "category": item["category"],
                    "known": item["known"],
                    "confidence": item["confidence"],
                    "source": item["source"],
                    "matches_expected": item["matches_expected"],
                }
                for item in report["frames"]
            ],
            "safety": {
                key: report[key]
                for key in (
                    "real_game_connected", "input_controller_created",
                    "keyboard_mouse_input_sent_to_game", "model_trained",
                    "coverage_counted", "dataset_imported",
                )
            },
        }, ensure_ascii=False, indent=2))
        return 0 if report["passed"] else 1
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
