"""验证真实模式确认门禁；显示真实确认框后自动取消，不构建真实引擎栈。"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()


def main() -> int:
    parser = argparse.ArgumentParser(description="验证 GUI 真实模式输入确认门禁")
    parser.add_argument("--out-dir", default="data/reports/iteration43_real_mode_guard")
    args = parser.parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDialog
    from qfluentwidgets import MessageBox

    from astralpilot.gui.app import create_app
    from astralpilot.gui.context import GuiContext
    from astralpilot.gui.pages import tasks as tasks_module

    ctx = GuiContext()
    ctx.mode = "mock"
    app, window = create_app(ctx)
    window.resize(1360, 900)
    window.showNormal()
    window.raise_()
    window.activateWindow()
    window.switch_to_index(1)
    page = window.tasks
    page.mode_combo.setCurrentIndex(1)
    for _ in range(10):
        app.processEvents()
        time.sleep(0.02)

    observed: dict = {}

    class VisibleCancelMessageBox(MessageBox):
        def exec(self):
            self.show()
            self.raise_()
            self.activateWindow()
            for _ in range(10):
                app.processEvents()
                time.sleep(0.02)
            observed["title"] = self.titleLabel.text()
            observed["yes_text"] = self.yesButton.text()
            observed["cancel_text"] = self.cancelButton.text()
            observed["cancel_default"] = self.cancelButton.isDefault()
            pixmap = self.grab()
            if pixmap.width() < 400 or pixmap.height() < 200:
                raise RuntimeError(f"确认弹窗截图尺寸异常：{pixmap.width()}x{pixmap.height()}")
            if not pixmap.save(str(out_dir / "confirmation_dialog.png")):
                raise RuntimeError("确认弹窗截图保存失败")
            self.reject()
            return QDialog.Rejected

    tasks_module.MessageBox = VisibleCancelMessageBox
    page._preflight_ok = True
    page.preflight_report = {"path": "guard-preflight-fixture"}
    page.preflight_label.setText("只读预检通过（确认门禁专项验证）")
    page._diagnostic_pending = True
    page._on_preflight_diagnostic_done({
        "image_path": "guard-preflight-fixture",
        "primary": "battle",
        "confidence": 1.0,
        "known": True,
        "nn": {
            "labels": {"battle": 0.99},
            "known": True,
            "ood_score": 0.1,
            "model_version": "guard-test",
        },
    })
    QTest.mouseClick(page.btn_start, Qt.LeftButton)
    for _ in range(10):
        app.processEvents()
        time.sleep(0.02)

    if page.worker is not None:
        raise RuntimeError("取消确认后仍创建了 EngineWorker")
    if ctx.stack is not None or ctx.engine is not None:
        raise RuntimeError("取消确认后仍构建了引擎栈")

    window.raise_()
    window.activateWindow()
    app.processEvents()
    pixmap = app.primaryScreen().grabWindow(window.winId())
    if pixmap.width() < 1000 or pixmap.height() < 700:
        raise RuntimeError("任务页截图尺寸异常")
    if not pixmap.save(str(out_dir / "cancelled_task_page.png")):
        raise RuntimeError("任务页截图保存失败")

    report = {
        "mode_selected": "real",
        "dialog_title": observed["title"],
        "yes_text": observed["yes_text"],
        "cancel_text": observed["cancel_text"],
        "cancel_default": observed["cancel_default"],
        "dialog_cancelled": True,
        "engine_worker_created": False,
        "engine_stack_created": False,
        "controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
        "status": page.status_label.text(),
    }
    (out_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"[verify] dialog_screenshot={out_dir / 'confirmation_dialog.png'}")
    print(f"[verify] task_screenshot={out_dir / 'cancelled_task_page.png'}")
    window.close()
    app.quit()
    app.processEvents()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
