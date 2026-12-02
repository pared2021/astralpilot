"""真实窗口只读采集取消验证；延时请求停止，不发送键鼠输入。"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main(argv: list[str] | None = None) -> int:
    from PySide6.QtCore import QCoreApplication, QTimer

    from astralpilot.core.config import Config
    from astralpilot.core.encoding import ensure_utf8_stdio
    from astralpilot.gui.workers import TargetCaptureWorker

    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="验证真实只读目标采集可中途取消")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--label", default="mail")
    parser.add_argument("--cancel-after", type=float, default=8.0)
    parser.add_argument("--max-attempts", type=int, default=5)
    parser.add_argument("--interval-seconds", type=float, default=5.0)
    args = parser.parse_args(argv)

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    app = QCoreApplication.instance() or QCoreApplication([])
    payloads: list[dict[str, Any]] = []
    errors: list[str] = []
    worker = TargetCaptureWorker(
        Config.load(),
        out_dir,
        args.label,
        max_attempts=args.max_attempts,
        interval_seconds=args.interval_seconds,
        background=True,
    )
    worker.done.connect(payloads.append)
    worker.failed.connect(errors.append)
    QTimer.singleShot(max(0, int(args.cancel_after * 1000)), worker.request_stop)
    started = time.perf_counter()
    worker.start()
    deadline = started + 90.0
    while worker.isRunning() and time.perf_counter() < deadline:
        app.processEvents()
        time.sleep(0.02)
    if worker.isRunning():
        worker.request_stop()
        worker.wait(10000)
    worker.wait(5000)
    for _ in range(10):
        app.processEvents()
        time.sleep(0.01)

    if errors:
        summary = {
            "schema_version": 1,
            "passed": False,
            "error": errors[0],
            "input_controller_created": False,
            "keyboard_mouse_input_sent_to_game": False,
        }
    elif not payloads:
        summary = {
            "schema_version": 1,
            "passed": False,
            "error": "worker 未返回结果",
            "input_controller_created": False,
            "keyboard_mouse_input_sent_to_game": False,
        }
    else:
        payload = payloads[0]
        report = payload.get("report", {})
        corpus = out_dir / "corpus"
        summary = {
            "schema_version": 1,
            "passed": (
                int(payload.get("exit_code", 1)) == 1
                and report.get("cancelled") is True
                and report.get("stop_reason") == "cancelled"
                and not corpus.exists()
            ),
            "exit_code": payload.get("exit_code"),
            "cancelled": report.get("cancelled"),
            "stop_reason": report.get("stop_reason"),
            "attempt_count": len(report.get("attempts", [])),
            "max_attempts": args.max_attempts,
            "corpus_exists": corpus.exists(),
            "wall_seconds": round(time.perf_counter() - started, 3),
            "input_controller_created": False,
            "keyboard_mouse_input_sent_to_game": False,
        }
    output = out_dir / "cancel_verification.json"
    output.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
