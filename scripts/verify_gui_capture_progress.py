"""offscreen GUI 真实窗口采集进度验证；不发送键鼠输入。"""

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
    parser = argparse.ArgumentParser(description="GUI 真实采集实时进度验证")
    parser.add_argument("--out-dir", default="data/reports/gui_capture_progress")
    parser.add_argument("--label", choices=("login", "main_menu", "daily_training", "mail"),
                        default="main_menu")
    parser.add_argument("--max-attempts", type=int, default=4)
    parser.add_argument("--interval-seconds", type=float, default=1.0)
    args = parser.parse_args(argv)
    if args.max_attempts < 1 or args.interval_seconds < 0:
        parser.error("次数必须为正且间隔不能为负")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from astralpilot.core.encoding import ensure_utf8_stdio
    ensure_utf8_stdio()

    from astralpilot.gui.app import create_app
    from astralpilot.gui.context import GuiContext

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    app, window = create_app(GuiContext())
    window.show()
    window.switch_to_index(8)
    page = window.target_capture
    page.target_combo.setCurrentIndex(page.target_combo.findData(args.label))
    page.attempts_spin.setValue(args.max_attempts)
    page.interval_spin.setValue(args.interval_seconds)
    page.static_frame_spin.setValue(3)
    page.out_dir_edit.setText(str(out_dir / "capture"))
    page._start_capture()
    worker = page.capture_worker
    if worker is None:
        raise RuntimeError("GUI 未创建 TargetCaptureWorker")

    events: list[dict] = []
    worker.progress.connect(events.append)
    mid_status = ""
    mid_progress = -1
    screenshot = out_dir / "capture_in_progress.png"
    deadline = time.time() + 120.0
    while worker.isRunning() and time.time() < deadline:
        app.processEvents()
        if events and not screenshot.exists():
            mid_status = page.status_label.text()
            mid_progress = page.progress.value()
            if not window.grab().save(str(screenshot)):
                raise RuntimeError("采集进度截图保存失败")
        time.sleep(0.02)
    if worker.isRunning():
        worker.request_stop()
        worker.wait(10000)
    worker.wait(5000)
    for _ in range(10):
        app.processEvents()
        time.sleep(0.02)

    report = page.capture_report or {}
    summary = {
        "schema_version": 1,
        "mode": "offscreen_gui_real_capture_progress",
        "label": args.label,
        "progress_events": events,
        "progress_event_count": len(events),
        "mid_run_status": mid_status,
        "mid_run_progress": mid_progress,
        "screenshot": str(screenshot),
        "screenshot_saved": screenshot.is_file(),
        "final_captured": report.get("captured"),
        "final_stop_reason": report.get("stop_reason"),
        "final_attempts": len(report.get("attempts") or []),
        "reuse_engine": report.get("reuse_engine"),
        "final_status": page.status_label.text(),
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
    return 0 if events and summary["screenshot_saved"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
