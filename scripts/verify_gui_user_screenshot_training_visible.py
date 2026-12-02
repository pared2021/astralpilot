"""可见窗口验证用户截图受控训练 UI；使用 fake worker，不训练模型。"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    os.environ.pop("QT_QPA_PLATFORM", None)
    from PySide6.QtCore import QObject, Signal

    from astralpilot.core.encoding import ensure_utf8_stdio
    ensure_utf8_stdio()

    from astralpilot.gui.app import create_app
    from astralpilot.gui.context import GuiContext
    from astralpilot.gui.pages import target_capture as page_module

    class FakeTrainingWorker(QObject):
        done = Signal(dict)
        failed = Signal(str)
        finished = Signal()

        def __init__(self, root, **kwargs):
            super().__init__()
            self.root = str(root)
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

    out_dir = ROOT / "data/reports/gui_user_screenshot_training_visible"
    out_dir.mkdir(parents=True, exist_ok=True)
    page_module.UserScreenshotTrainingWorker = FakeTrainingWorker
    ctx = GuiContext()
    ctx.mode = "mock"
    ctx.ensure_mock_env("daily")
    app, window = create_app(ctx)
    window.show()
    window.switch_to_index(8)
    for _ in range(8):
        app.processEvents()

    page = window.target_capture
    root = out_dir / "ui_root"
    page.user_training_root_edit.setText(str(root))
    page.user_training_build_edit.setText("build.json")
    page.user_training_evaluation_edit.setText("evaluation.json")
    page.user_training_model_edit.setText("model")
    page.user_training_out_edit.setText("training.json")
    page.user_training_epochs_spin.setValue(6)
    page.user_training_device_combo.setCurrentIndex(page.user_training_device_combo.findData("cpu"))
    page.btn_user_training.click()
    worker = page.user_training_worker
    assert isinstance(worker, FakeTrainingWorker)
    assert worker.running is True
    assert worker.kwargs["epochs"] == 6
    assert worker.kwargs["device"] == "cpu"
    assert page.btn_user_training.isEnabled() is False
    assert page.btn_user_evaluation.isEnabled() is False

    worker.finish({
        "mode": "user_screenshot_controlled_training",
        "status": "preflight_blocked",
        "model_trained": False,
        "model_path": None,
        "preflight": {"blocking_checks": ["real_independent_corpus", "human_confirmed_imports"]},
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "dataset_imported": False,
        "coverage_counted": False,
    })
    for _ in range(8):
        app.processEvents()
    assert "preflight_blocked" in page.user_training_status_label.text()
    assert page.btn_user_training.isEnabled() is True

    card = page.btn_user_training.parentWidget()
    assert card is not None
    screenshot = out_dir / "controlled_training.png"
    assert card.grab().save(str(screenshot))
    report = {
        "schema_version": 1,
        "mode": "visible_gui_user_screenshot_training",
        "fake_worker": True,
        "worker_started": True,
        "controls_disabled_while_busy": True,
        "status_visible": "preflight_blocked" in page.user_training_status_label.text(),
        "model_trained": False,
        "model_created": False,
        "dataset_imported": False,
        "coverage_counted": False,
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "screenshot": str(screenshot),
        "screenshot_sha256": hashlib.sha256(screenshot.read_bytes()).hexdigest(),
    }
    (out_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    window.close()
    app.processEvents()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status_visible"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
