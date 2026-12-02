"""按记录顺序回放只读采集进度；不创建输入控制器，不发送键鼠输入。"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="回放只读目标采集报告的进度事件")
    parser.add_argument("--report", required=True, help="target_capture_report.json 路径")
    parser.add_argument("--delay", type=float, default=0.0, help="事件之间的回放间隔秒数")
    parser.add_argument("--output", default=None, help="可选回放结果 JSON 路径")
    args = parser.parse_args(argv)
    if not math.isfinite(args.delay) or args.delay < 0:
        parser.error("delay 必须为有限非负数")
    return args


def load_report(path: str | Path) -> dict[str, Any]:
    source = Path(path).resolve()
    report = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(report, dict) or report.get("schema_version") != 1:
        raise ValueError(f"采集报告格式不受支持：{source}")
    if report.get("mode") != "read_only_target_capture":
        raise ValueError("只能回放 read_only_target_capture 报告")
    if not isinstance(report.get("attempts"), list):
        raise ValueError("采集报告 attempts 必须为列表")
    if not isinstance(report.get("progress_events"), list):
        raise ValueError("采集报告缺少 progress_events 列表")
    return report


def _validate_event(event: Any, index: int) -> dict[str, Any]:
    if not isinstance(event, dict):
        raise ValueError(f"progress_events[{index}] 必须为对象")
    if type(event.get("attempt")) is not int or event["attempt"] != index + 1:
        raise ValueError(f"progress_events[{index}].attempt 序号不连续")
    if type(event.get("max_attempts")) is not int or event["max_attempts"] < 1:
        raise ValueError(f"progress_events[{index}].max_attempts 必须为正整数")
    if not isinstance(event.get("screen_id"), str):
        raise ValueError(f"progress_events[{index}].screen_id 必须为字符串")
    for field in ("known", "semantic_match", "duplicate", "target_observed"):
        if not isinstance(event.get(field), bool):
            raise ValueError(f"progress_events[{index}].{field} 必须为布尔值")
    confidence = event.get("confidence")
    if (
        isinstance(confidence, bool)
        or not isinstance(confidence, (int, float))
        or not math.isfinite(float(confidence))
        or not 0 <= float(confidence) <= 1
    ):
        raise ValueError(f"progress_events[{index}].confidence 必须在 0 到 1 之间")
    if type(event.get("duplicate_frames")) is not int or event["duplicate_frames"] < 0:
        raise ValueError(f"progress_events[{index}].duplicate_frames 必须为非负整数")
    if type(event.get("static_frame_limit")) is not int or event["static_frame_limit"] < 1:
        raise ValueError(f"progress_events[{index}].static_frame_limit 必须为正整数")
    frame_path = event.get("path")
    if not isinstance(frame_path, str) or not frame_path or not Path(frame_path).is_absolute():
        raise ValueError(f"progress_events[{index}].path 必须为绝对路径")
    return event


def replay_report(
    report: dict[str, Any],
    *,
    delay_seconds: float = 0.0,
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    if not math.isfinite(delay_seconds) or delay_seconds < 0:
        raise ValueError("delay_seconds 必须为有限非负数")
    attempts = report.get("attempts")
    events = report.get("progress_events")
    if not isinstance(attempts, list) or not isinstance(events, list):
        raise ValueError("采集报告必须包含 attempts 和 progress_events 列表")
    if not events:
        raise ValueError("采集报告没有可回放的 progress_events")
    if len(events) != len(attempts):
        raise ValueError(
            f"进度事件数 {len(events)} 与 attempt 数 {len(attempts)} 不一致"
        )
    checked = [_validate_event(event, index) for index, event in enumerate(events)]
    for event, attempt in zip(checked, attempts, strict=True):
        if not isinstance(attempt, dict):
            raise ValueError(f"attempts[{event['attempt'] - 1}] 必须为对象")
        if attempt.get("attempt") != event["attempt"] or attempt.get("path") != event["path"]:
            raise ValueError(f"attempt {event['attempt']} 与进度事件不一致")

    missing_frames = [event["path"] for event in checked if not Path(event["path"]).is_file()]
    output = emit or (lambda event: print(json.dumps(event, ensure_ascii=False)))
    for index, event in enumerate(checked):
        output(event)
        if delay_seconds > 0 and index + 1 < len(checked):
            time.sleep(delay_seconds)
    return {
        "schema_version": 1,
        "mode": "read_only_capture_report_replay",
        "event_count": len(checked),
        "attempt_count": len(attempts),
        "sequence_valid": True,
        "all_frames_exist": not missing_frames,
        "missing_frames": missing_frames,
        "input_controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
        "passed": not missing_frames,
    }


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    args = parse_args(argv)
    try:
        report = load_report(args.report)
        summary = replay_report(report, delay_seconds=args.delay)
        summary["source_report"] = str(Path(args.report).resolve())
        if args.output:
            write_report(Path(args.output).resolve(), summary)
    except (OSError, ValueError) as exc:
        summary = {
            "schema_version": 1,
            "mode": "read_only_capture_report_replay",
            "source_report": str(Path(args.report).resolve()),
            "passed": False,
            "input_controller_created": False,
            "keyboard_mouse_input_sent_to_game": False,
            "error_type": type(exc).__name__,
            "error": str(exc),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
