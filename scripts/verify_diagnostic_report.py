"""在可见 GUI 中验证真实截图的诊断报告导出。"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import traceback
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()


def main() -> int:
    parser = argparse.ArgumentParser(description="验证 GUI 诊断报告 JSON 导出")
    parser.add_argument("--image", required=True, help="16:9 截图路径")
    parser.add_argument("--report", required=True, help="输出 JSON 路径")
    parser.add_argument("--screenshot", required=True, help="输出 GUI 截图路径")
    parser.add_argument("--task", default="main_story", choices=["daily", "main_story", "chest", "farming"])
    args = parser.parse_args()

    image = Path(args.image).resolve()
    report_path = Path(args.report).resolve()
    screenshot_path = Path(args.screenshot).resolve()
    if not image.is_file():
        raise FileNotFoundError(image)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    screenshot_path.parent.mkdir(parents=True, exist_ok=True)

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from astralpilot.gui.app import create_app
    from astralpilot.gui.context import GuiContext
    from astralpilot.gui.pages import diagnostic

    ctx = GuiContext()
    ctx.mode = "mock"
    app, window = create_app(ctx)
    window.resize(1360, 900)
    window.showNormal()
    window.raise_()
    window.activateWindow()
    window.switch_to_index(2)
    page = window.diagnostic
    with patch.object(
        diagnostic.QFileDialog, "getOpenFileName", return_value=(str(image), ""),
    ):
        page._choose_image()
    page.task_combo.setCurrentIndex(page.task_combo.findData(args.task))
    app.processEvents()
    page._start()

    deadline = time.monotonic() + 180
    while page.worker is not None and page.worker.isRunning():
        if time.monotonic() > deadline:
            raise TimeoutError("GUI 识别超过 180 秒")
        app.processEvents()
        time.sleep(0.05)
    app.processEvents()
    if page.last_result is None:
        raise RuntimeError(f"GUI 未生成识别结果：{page.status_label.text()}")

    with patch.object(
        diagnostic.QFileDialog, "getSaveFileName", return_value=(str(report_path), ""),
    ):
        QTest.mouseClick(page.btn_save_report, Qt.LeftButton)
    for _ in range(10):
        app.processEvents()
        time.sleep(0.05)
    if not report_path.is_file():
        raise RuntimeError(f"GUI 未写出报告：{page.status_label.text()}")
    window.raise_()
    window.activateWindow()
    app.processEvents()
    pixmap = app.primaryScreen().grabWindow(window.winId())
    print(f"[verify] window_size={window.width()}x{window.height()} grab={pixmap.width()}x{pixmap.height()}")
    if pixmap.width() < 1000 or pixmap.height() < 700:
        raise RuntimeError("GUI 截图尺寸异常，拒绝保存空白证据")
    if not pixmap.save(str(screenshot_path)):
        raise RuntimeError(f"GUI 截图保存失败：{screenshot_path}")

    report = json.loads(report_path.read_text(encoding="utf-8"))
    decision = report["result"]["decision"]
    assert report["schema_version"] == 1
    assert report["mode"] == "offline_dry_run"
    assert report["image"]["sha256"] == hashlib.sha256(image.read_bytes()).hexdigest()
    assert decision["dry_run"] is True
    assert decision["input_sent"] is False
    print(f"[verify] primary={report['result']['primary']}")
    print(f"[verify] task={decision['task_id']} action={decision['describe']}")
    print(f"[verify] dry_run={decision['dry_run']} input_sent={decision['input_sent']}")
    print(f"[verify] report={report_path} bytes={report_path.stat().st_size}")
    print(f"[verify] screenshot={screenshot_path} bytes={screenshot_path.stat().st_size}")
    print(f"[verify] status={page.status_label.text()}")
    window.close()
    app.quit()
    app.processEvents()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc()
        raise SystemExit(1)
