"""回放真实手机菜单/任务页前后帧；只读验证 task_menu 识别与模板证据。"""

from __future__ import annotations

import argparse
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
from astralpilot.core.types import Frame  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402
from scripts.verify_real_mode import RealPerceptionRunner  # noqa: E402


def _load_frame(path: Path, seq: int) -> Frame:
    image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.size == 0:
        raise ValueError(f"无法解码图片: {path}")
    return Frame(image=image, seq=seq, source="offline_real")


def _best_template(result: dict[str, Any], template_id: str) -> float:
    return max(
        (float(item["score"]) for item in result["templates"] if item["template_id"] == template_id),
        default=0.0,
    )


def verify(
    before_path: str | Path,
    after_path: str | Path,
    out_report_path: str | Path,
    *,
    nn_device: str = "cpu",
) -> dict[str, Any]:
    before_path = Path(before_path).expanduser().resolve()
    after_path = Path(after_path).expanduser().resolve()
    runner = RealPerceptionRunner(str(ASSETS_DIR / "templates"), nn_device=nn_device)
    before = runner.perceive(_load_frame(before_path, 1))
    after = runner.perceive(_load_frame(after_path, 2))
    before_button = _best_template(before, "real/phone_menu/btn_tasks_real")
    after_title = _best_template(after, "real/task_menu/title_real")
    passed = (
        before_button >= 0.90
        and after_title >= 0.90
        and after["screen_id"] == "task_menu"
        and after["known"] is True
    )
    report = {
        "schema_version": 1,
        "mode": "offline_real_frame_replay",
        "passed": passed,
        "before": {"path": str(before_path), **before},
        "after": {"path": str(after_path), **after},
        "checks": {
            "before_task_button_score": before_button,
            "after_task_title_score": after_title,
            "after_screen_id": after["screen_id"],
            "after_known": after["known"],
        },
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
    parser = argparse.ArgumentParser(description="只读回放真实 task_menu 前后帧")
    parser.add_argument("--before", required=True)
    parser.add_argument("--after", required=True)
    parser.add_argument("--out-report", required=True)
    parser.add_argument("--nn-device", default="cpu")
    args = parser.parse_args(argv)
    try:
        report = verify(args.before, args.after, args.out_report, nn_device=args.nn_device)
        print(json.dumps({
            "passed": report["passed"],
            "checks": report["checks"],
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
