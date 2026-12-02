"""offscreen GUI 真实窗口单帧任务观察验证；不发送键鼠输入。"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="GUI 真实窗口只读任务观察验证")
    parser.add_argument("--out-dir", default="data/reports/iteration158_gui_task_observer/real_gui")
    parser.add_argument("--task", choices=("daily", "main_story", "chest", "farming"), default="daily")
    parser.add_argument("--max-attempts", type=int, default=1)
    parser.add_argument("--interval-seconds", type=float, default=0.0)
    args = parser.parse_args(argv)
    if args.max_attempts < 1:
        parser.error("--max-attempts 必须为正整数")
    if args.interval_seconds < 0:
        parser.error("--interval-seconds 不能为负数")
    return args


def summarize_timeline(report: dict) -> tuple[list[dict], dict[str, int]]:
    timeline = report.get("timeline", [])
    counts = {
        kind: sum(item.get("kind") == kind for item in timeline)
        for kind in sorted({item.get("kind") for item in timeline})
    }
    return timeline, counts


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from astralpilot.core.encoding import ensure_utf8_stdio
    ensure_utf8_stdio()

    from astralpilot.gui.app import create_app
    from astralpilot.gui.context import GuiContext

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    ctx = GuiContext()
    app, window = create_app(ctx)
    window.show()
    window.switch_to_index(8)
    for _ in range(8):
        app.processEvents()
        time.sleep(0.02)

    page = window.target_capture
    page.observer_task_combo.setCurrentIndex(page.observer_task_combo.findData(args.task))
    page.observer_attempts_spin.setValue(args.max_attempts)
    page.observer_interval_spin.setValue(args.interval_seconds)
    page.observer_out_dir_edit.setText(str(out_dir / "observation"))
    page._start_observer()
    worker = page.observer_worker
    if worker is None:
        raise RuntimeError("GUI 未创建 TaskObserverWorker")

    deadline = time.time() + 90.0
    while worker.isRunning() and time.time() < deadline:
        app.processEvents()
        time.sleep(0.05)
    if worker.isRunning():
        worker.request_stop()
        worker.wait(10000)
    worker.wait(5000)
    for _ in range(10):
        app.processEvents()
        time.sleep(0.02)
    page.ensureWidgetVisible(page.observer_suggestion_events_label)
    for _ in range(5):
        app.processEvents()
        time.sleep(0.02)
    suggestion_events_center = page.observer_suggestion_events_label.mapTo(
        page.viewport(), page.observer_suggestion_events_label.rect().center()
    )
    suggestion_events_visible = page.viewport().rect().contains(suggestion_events_center)

    report = page.observer_report
    if not isinstance(report, dict):
        raise RuntimeError("GUI 未收到任务观察报告")
    pixmap = window.grab()
    screenshot = out_dir / "main_window.png"
    screenshot_ok = pixmap.save(str(screenshot))
    timeline, timeline_counts = summarize_timeline(report)
    summary = {
        "schema_version": 1,
        "mode": "offscreen_gui_real_window_observer",
        "worker_created": True,
        "observer_complete": report.get("complete"),
        "stop_reason": report.get("stop_reason"),
        "aggregate": report.get("aggregate"),
        "frame_count": len(report.get("frames", [])),
        "reuse_engine": report.get("reuse_engine"),
        "task_suggestion": (
            report["frames"][-1].get("suggestion")
            if report.get("frames") else None
        ),
        "frame_hashes": [item.get("sha256") for item in report.get("frames", [])],
        "timeline": timeline,
        "timeline_event_counts": timeline_counts,
        "observation_report": report.get("report_path"),
        "gui_complete_label": page.observer_summary["complete"].text(),
        "gui_required_label": page.observer_summary["required"].text(),
        "gui_stop_label": page.observer_summary["stop_reason"].text(),
        "gui_suggestion_counts": page.observer_summary["suggestions"].text(),
        "gui_suggestion_events": page.observer_suggestion_events_label.text(),
        "gui_suggestion_events_visible": suggestion_events_visible,
        "gui_status": page.observer_status_label.text(),
        "screenshot": str(screenshot),
        "screenshot_saved": screenshot_ok,
        "input_controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
    }
    (out_dir / "report.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    window.close()
    app.processEvents()
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if (
        screenshot_ok
        and summary["frame_count"] >= 1
        and suggestion_events_visible
    ) else 1


if __name__ == "__main__":
    raise SystemExit(main())
