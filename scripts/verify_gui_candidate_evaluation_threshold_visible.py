"""可见窗口验证评测阈值；真实 worker 处理空导入目录，必须失败关闭。"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    os.environ.pop("QT_QPA_PLATFORM", None)
    from PySide6.QtCore import QPoint

    from astralpilot.core.encoding import ensure_utf8_stdio
    ensure_utf8_stdio()

    from astralpilot.gui.app import create_app
    from astralpilot.gui.context import GuiContext
    from astralpilot.gui.workers import AuditedImportEvaluationWorker

    out_dir = ROOT / "data/reports/gui_candidate_evaluation_threshold_visible"
    out_dir.mkdir(parents=True, exist_ok=True)
    evaluation_path = out_dir / "evaluation.json"
    screenshot_path = out_dir / "evaluation_threshold.png"
    ctx = GuiContext()
    ctx.mode = "mock"
    ctx.ensure_mock_env("daily")
    app, window = create_app(ctx)
    window.show()
    window.switch_to_index(9)
    for _ in range(8):
        app.processEvents()

    page = window.audited_candidates
    invalid_threshold_blocked = False
    threshold_change_invalidated = False
    empty_imports_removed = False
    try:
        with tempfile.TemporaryDirectory(prefix="empty_imports_", dir=out_dir) as temporary:
            import_root = Path(temporary)
            page.import_root_edit.setText(str(import_root))
            page.evaluation_out_edit.setText(str(evaluation_path))
            page.evaluation_threshold_edit.setText("1.01")
            page._start_evaluation()
            invalid_threshold_blocked = (
                page.evaluation_worker is None
                and "0 到 1" in page.evaluation_status.text()
            )
            assert invalid_threshold_blocked

            page.evaluation_threshold_edit.setText("0.95")
            page._start_evaluation()
            worker = page.evaluation_worker
            assert isinstance(worker, AuditedImportEvaluationWorker)
            assert worker.min_known_rate == 0.95
            deadline = time.monotonic() + 30
            while worker.isRunning() and time.monotonic() < deadline:
                app.processEvents()
                worker.wait(20)
            assert not worker.isRunning(), "评测 worker 超时"
            for _ in range(8):
                app.processEvents()

            report = page.evaluation_report
            assert report is not None, page.evaluation_status.text()
            assert report["status"] == "no_user_confirmed_imports"
            assert report["receipts_seen"] == 0
            assert report["samples_loaded"] == 0
            assert report["real_samples"] == 0
            assert report["min_known_rate"] == 0.95
            assert report["evaluation_passed"] is False
            assert report["real_evaluation_passed"] is False
            assert all(report.get(key) is False for key in (
                "game_window_connected",
                "input_controller_created",
                "keyboard_mouse_input_sent",
                "model_trained",
                "coverage_counted",
                "dataset_imported",
                "corpus_created",
            ))
            assert "真实评测未通过" in page.evaluation_status.text()

            button_y = page.btn_evaluation.mapTo(page.body, QPoint(0, 0)).y()
            page.verticalScrollBar().setValue(max(0, button_y - 100))
            for _ in range(4):
                app.processEvents()
            assert page.grab().save(str(screenshot_path))
            assert screenshot_path.is_file() and screenshot_path.stat().st_size > 0

            page.evaluation_threshold_edit.setText("0.99")
            threshold_change_invalidated = (
                page.evaluation_report is None
                and page.evaluation_status.text() == "尚未评测"
            )
            assert threshold_change_invalidated
        empty_imports_removed = not import_root.exists()

        stored = json.loads(evaluation_path.read_text(encoding="utf-8"))
        result = {
            "schema_version": 1,
            "mode": "visible_gui_candidate_evaluation_threshold",
            "worker": type(worker).__name__,
            "requested_min_known_rate": 0.95,
            "invalid_threshold_blocked": invalid_threshold_blocked,
            "threshold_change_invalidated": threshold_change_invalidated,
            "status": stored["status"],
            "receipts_seen": stored["receipts_seen"],
            "samples_loaded": stored["samples_loaded"],
            "real_samples": stored["real_samples"],
            "min_known_rate": stored["min_known_rate"],
            "evaluation_passed": stored["evaluation_passed"],
            "real_evaluation_passed": stored["real_evaluation_passed"],
            "empty_imports_removed": empty_imports_removed,
            "evaluation_report": str(evaluation_path),
            "evaluation_report_sha256": hashlib.sha256(evaluation_path.read_bytes()).hexdigest(),
            "screenshot": str(screenshot_path),
            "screenshot_sha256": hashlib.sha256(screenshot_path.read_bytes()).hexdigest(),
            "review_files_written": False,
            "game_window_connected": stored["game_window_connected"],
            "input_controller_created": stored["input_controller_created"],
            "keyboard_mouse_input_sent": stored["keyboard_mouse_input_sent"],
            "coverage_counted": stored["coverage_counted"],
            "dataset_imported": stored["dataset_imported"],
            "corpus_created": stored["corpus_created"],
            "model_trained": stored["model_trained"],
        }
        report_path = out_dir / "report.json"
        report_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    finally:
        window.close()
        app.processEvents()


if __name__ == "__main__":
    raise SystemExit(main())
