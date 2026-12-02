"""可见窗口验证用户截图导入 UI；使用 fake worker，不写真实数据。"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import cv2
import numpy as np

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
        finished = Signal()

        def __init__(self, image_paths, **kwargs):
            super().__init__()
            self.image_paths = [str(path) for path in image_paths]
            self.kwargs = kwargs
            self.running = False

        def start(self):
            self.running = True

        def isRunning(self):
            return self.running

        def finish(self, result):
            self.running = False
            self.done.emit(result)
            self.finished.emit()

    class FakeEvaluationWorker(QObject):
        done = Signal(dict)
        failed = Signal(str)
        finished = Signal()

        def __init__(self, import_root, *, out_path, min_known_rate=0.95, **kwargs):
            super().__init__()
            self.import_root = str(import_root)
            self.out_path = str(out_path)
            self.min_known_rate = min_known_rate
            self.running = False

        def start(self):
            self.running = True

        def isRunning(self):
            return self.running

        def finish(self, result):
            self.running = False
            self.done.emit(result)
            self.finished.emit()

    out_dir = ROOT / "data/reports/gui_user_screenshot_import_visible"
    out_dir.mkdir(parents=True, exist_ok=True)
    source_dir = out_dir / "source"
    source_dir.mkdir(parents=True, exist_ok=True)
    images = []
    for index in range(2):
        path = source_dir / f"mail_{index}.png"
        assert cv2.imwrite(str(path), np.full((720 + index * 40, 1280, 3), 40 + index * 50, dtype=np.uint8))
        images.append(path)

    page_module.UserScreenshotImportWorker = FakeWorker
    page_module.UserScreenshotEvaluationWorker = FakeEvaluationWorker
    page_module.QFileDialog.getOpenFileNames = (
        lambda *args, **kwargs: ([str(path) for path in images], "PNG (*.png)")
    )
    ctx = GuiContext()
    ctx.mode = "mock"
    ctx.ensure_mock_env("daily")
    app, window = create_app(ctx)
    window.show()
    window.switch_to_index(8)
    for _ in range(8):
        app.processEvents()

    page = window.target_capture
    page.user_label_combo.setCurrentIndex(page.user_label_combo.findData("mail"))
    page.user_import_root_edit.setText(str(out_dir / "ui_output"))
    page.btn_user_choose.click()
    assert page.user_image_paths == images
    page.user_provenance_edit.setText("visible UI test only")
    page.btn_user_import.click()
    blocked_without_attestation = page.user_import_worker is None
    assert blocked_without_attestation
    assert "确认真实截图声明" in page.user_import_status_label.text()

    page.user_real_confirm_check.setChecked(True)
    page.btn_user_import.click()
    worker = page.user_import_worker
    assert isinstance(worker, FakeWorker)
    assert worker.running is True
    assert worker.image_paths == [str(path) for path in images]
    assert worker.kwargs["label"] == "mail"
    assert worker.kwargs["provenance"] == "visible UI test only"
    assert page.btn_user_import.isEnabled() is False
    assert page.btn_capture.isEnabled() is False

    worker.finish({
        "mode": "user_provided_screenshot_import",
        "fixture": False,
        "imported": 2,
        "dataset": {"dataset_check": {"loadable": True}},
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "model_trained": False,
        "coverage_counted": False,
    })
    for _ in range(8):
        app.processEvents()
    assert "导入完成" in page.user_import_status_label.text()
    assert page.btn_user_import.isEnabled() is True

    page.user_evaluation_threshold_edit.setText("nan")
    page.btn_user_evaluation.click()
    invalid_threshold_blocked = page.user_evaluation_worker is None
    assert invalid_threshold_blocked
    assert "0 到 1" in page.user_evaluation_status_label.text()

    page.user_evaluation_threshold_edit.setText("0.95")
    page.user_evaluation_out_edit.setText(str(out_dir / "ui_evaluation.json"))
    page.btn_user_evaluation.click()
    evaluation_worker = page.user_evaluation_worker
    assert isinstance(evaluation_worker, FakeEvaluationWorker)
    assert evaluation_worker.running is True
    assert evaluation_worker.min_known_rate == 0.95
    assert page.btn_user_evaluation.isEnabled() is False
    evaluation_worker.finish({
        "mode": "user_screenshot_import_evaluation",
        "status": "no_user_screenshot_imports",
        "batches_seen": 0,
        "real_samples": 0,
        "min_known_rate": 0.95,
        "evaluation_passed": False,
        "real_evaluation_passed": False,
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "dataset_imported": False,
        "model_trained": False,
        "coverage_counted": False,
        "corpus_created": False,
    })
    for _ in range(8):
        app.processEvents()
    assert "no_user_screenshot_imports" in page.user_evaluation_status_label.text()
    assert page.btn_user_evaluation.isEnabled() is True

    button_y = page.btn_user_evaluation.mapTo(page.body, QPoint(0, 0)).y()
    page.verticalScrollBar().setValue(max(0, button_y - 120))
    for _ in range(4):
        app.processEvents()
    card = page.btn_user_import.parentWidget()
    assert card is not None
    screenshot = out_dir / "user_screenshot_import.png"
    assert card.grab().save(str(screenshot))
    assert screenshot.is_file() and screenshot.stat().st_size > 0

    report = {
        "schema_version": 1,
        "mode": "visible_gui_user_screenshot_import",
        "fake_worker": True,
        "selected_images": len(page.user_image_paths),
        "blocked_without_attestation": blocked_without_attestation,
        "worker_started": True,
        "controls_disabled_while_busy": True,
        "completed_status_visible": "导入完成" in page.user_import_status_label.text(),
        "evaluation_invalid_threshold_blocked": invalid_threshold_blocked,
        "evaluation_worker_started": True,
        "evaluation_status_visible": "no_user_screenshot_imports" in page.user_evaluation_status_label.text(),
        "screenshot": str(screenshot),
        "screenshot_sha256": hashlib.sha256(screenshot.read_bytes()).hexdigest(),
        "real_data_written": False,
        "corpus_created": False,
        "dataset_imported": False,
        "model_trained": False,
        "coverage_counted": False,
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    }
    (out_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    window.close()
    app.processEvents()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["completed_status_visible"] and report["evaluation_status_visible"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
