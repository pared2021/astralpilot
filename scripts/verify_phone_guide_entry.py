"""只读回放真实手机菜单帧，定位“指南”入口；不连接游戏、不发送输入。"""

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

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.core.types import Frame, Rect  # noqa: E402
from astralpilot.perception.ocr import OcrConfig, OcrEngine  # noqa: E402
from astralpilot.perception.phone_menu import locate_guide_entry  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402

PHONE_MENU_ROI = Rect(1200, 600, 620, 420)


def verify(image_path: str | Path, out_report_path: str | Path) -> dict[str, Any]:
    path = Path(image_path).expanduser().resolve()
    data = path.read_bytes()
    image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.size == 0:
        raise ValueError(f"无法解码图片: {path}")
    frame = Frame(image=image, seq=1, source="offline_real")
    ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
    hits = ocr.recognize(frame, [PHONE_MENU_ROI], force=True)
    evidence = {
        "screen_id": "unknown",
        "ocr": [
            {"text": hit.text, "score": round(float(hit.score), 5),
             "rect": list(hit.rect.as_tuple())}
            for hit in hits
        ],
    }
    result = locate_guide_entry(evidence)
    report = {
        "schema_version": 1,
        "mode": "offline_real_phone_guide_locator",
        "passed": result["known"],
        "image_path": str(path),
        "image_sha256": hashlib.sha256(data).hexdigest(),
        "width": image.shape[1],
        "height": image.shape[0],
        "ocr": evidence["ocr"],
        "result": result,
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
    parser = argparse.ArgumentParser(description="只读定位真实手机菜单指南入口")
    parser.add_argument("--image", required=True)
    parser.add_argument("--out-report", required=True)
    args = parser.parse_args(argv)
    try:
        report = verify(args.image, args.out_report)
        print(json.dumps({
            "passed": report["passed"],
            "result": report["result"],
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
