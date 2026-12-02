"""可见窗口验证候选审计入队按钮；使用 mock 采集结果，不连接游戏、不发送输入。"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    os.environ.pop("QT_QPA_PLATFORM", None)
    from PySide6.QtCore import QObject, QPoint, Signal

    from astralpilot.core.encoding import ensure_utf8_stdio
    ensure_utf8_stdio()

    from astralpilot.gui.app import create_app
    from astralpilot.gui.context import GuiContext
    from astralpilot.gui.pages import target_capture as page_module

    class FakeWorker(QObject):
        done = Signal(dict)
        failed = Signal(str)

        def __init__(self, *args, **kwargs):
            super().__init__()
            self.running = False

        def start(self):
            self.running = True

        def isRunning(self):
            return self.running

        def finish(self, result):
            self.running = False
            self.done.emit(result)

    out_dir = ROOT / "data/reports/gui_candidate_queue_visible"
    out_dir.mkdir(parents=True, exist_ok=True)
    ctx = GuiContext()
    ctx.mode = "mock"
    ctx.ensure_mock_env("daily")
    app, window = create_app(ctx)
    window.show()
    window.switch_to_index(8)
    for _ in range(8):
        app.processEvents()
        time.sleep(0.02)

    page = window.target_capture
    page_module.CandidateAuditQueueWorker = FakeWorker
    page.target_combo.setCurrentIndex(page.target_combo.findData("mail"))
    fixture = ROOT / "data/reports/iteration76_real_checklist/fixtures/mail.png"
    page._on_capture_done({
        "exit_code": 0,
        "report": {
            "captured": True,
            "stop_reason": "target_observed",
            "capture": {"label": "mail", "manifest_path": str(fixture)},
            "attempts": [{
                "path": str(fixture), "screen_id": "mail", "known": True,
                "confidence": 0.93, "semantic_match": True,
                "nn": {"known": True, "ood_score": 0.12, "labels": {"mail": 0.93}},
                "sources": {"ocr": 0.9}, "elapsed_ms": 12.5,
            }],
        },
    })
    page.ensureWidgetVisible(page.btn_candidate_queue)
    app.processEvents()
    enabled = page.btn_candidate_queue.isEnabled()
    page._start_candidate_queue()
    page.candidate_worker.finish({
        "audit": {"counts": {"mail": {"strong": 1, "semantic_only": 0, "rejected": 0}}},
        "queue": {"queued": 1, "pending_review": 1},
        "queue_error": "",
    })
    for _ in range(6):
        app.processEvents()
        time.sleep(0.02)
    page.ensureWidgetVisible(page.btn_candidate_queue)
    button_y = page.btn_candidate_queue.mapTo(page.body, QPoint(0, 0)).y()
    page.verticalScrollBar().setValue(max(0, button_y - 40))
    app.processEvents()
    button_path = out_dir / "candidate_queue_button.png"
    page_path = out_dir / "target_capture_page.png"
    button_saved = page.btn_candidate_queue.grab().save(str(button_path))
    page_saved = page.grab().save(str(page_path))
    report = {
        "schema_version": 1,
        "mode": "visible_mock_gui_candidate_queue",
        "button_enabled_after_capture": enabled,
        "candidate_status": page.candidate_status_label.text(),
        "imported": page.imported,
        "button_screenshot": str(button_path),
        "page_screenshot": str(page_path),
        "button_screenshot_sha256": hashlib.sha256(button_path.read_bytes()).hexdigest(),
        "page_screenshot_sha256": hashlib.sha256(page_path.read_bytes()).hexdigest(),
        "button_screenshot_saved": button_saved,
        "page_screenshot_saved": page_saved,
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "dataset_imported": False,
        "model_trained": False,
    }
    (out_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    window.close()
    app.processEvents()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if enabled and button_saved and page_saved and not page.imported else 1


if __name__ == "__main__":
    raise SystemExit(main())
