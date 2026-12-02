"""在可见 GUI 中验证日志按当前筛选只读导出。"""

from __future__ import annotations

import argparse
import atexit
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()


def _process(app, count: int = 10) -> None:
    for _ in range(count):
        app.processEvents()
        time.sleep(0.02)


def main() -> int:
    parser = argparse.ArgumentParser(description="验证 GUI 日志筛选导出")
    parser.add_argument("--out-dir", default="data/reports/iteration74_log_export")
    args = parser.parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from astralpilot.core.config import resolve
    from astralpilot.gui.app import create_app
    from astralpilot.gui.context import GuiContext

    ctx = GuiContext()
    app, window = create_app(ctx)
    window.resize(1360, 900)
    window.showNormal()
    window.raise_()
    window.activateWindow()
    window.switch_to_index(7)
    page = window.logpage
    cleanup_state = {"done": False}

    def cleanup() -> None:
        if cleanup_state["done"]:
            return
        cleanup_state["done"] = True
        window.close()
        app.quit()
        app.processEvents()
        ctx.store.close()

    atexit.register(cleanup)
    _process(app)
    for index in range(30):
        level = "ERROR" if index % 9 == 0 else ("WARNING" if index % 4 == 0 else "INFO")
        page._on_bus_log({"level": level, "message": f"导出测试日志 {index:03d}"})
    page.warnings_only.setChecked(True)
    _process(app)
    before_records = list(page._records)
    before_view = page.view.toPlainText()
    before_count = page.count_label.text()
    expected = [record for record in before_records if record[0] in {"WARNING", "WARN", "ERROR", "CRITICAL", "ALERT"}]
    export_dir = resolve("data/reports/log_exports")
    existing = set(export_dir.glob("astralpilot_*.log")) if export_dir.exists() else set()

    QTest.mouseClick(page.btn_export, Qt.LeftButton)
    _process(app)
    report = page.last_export_report
    if report is None:
        raise RuntimeError(f"点击导出日志后未生成报告：{page.export_hint.text()}")
    source = Path(report["path"])
    if not source.exists() or source in existing:
        raise RuntimeError("导出文件不存在或不是本次新生成")
    data = source.read_bytes()
    content = data.decode("utf-8")
    if report["written"] != len(expected):
        raise RuntimeError(f"导出条数 {report['written']}，期望 {len(expected)}")
    if "[INFO]" in content:
        raise RuntimeError("警告筛选导出包含了 INFO 日志")
    for level, message, _timestamp in expected:
        if f"[{level}]" not in content or message not in content:
            raise RuntimeError(f"导出内容缺少 {level} 日志：{message}")
    if report["sha256"] != hashlib.sha256(data).hexdigest():
        raise RuntimeError("导出文件 SHA-256 不匹配")
    if page._records != before_records or page.view.toPlainText() != before_view:
        raise RuntimeError("导出操作修改了日志记录或视图")
    if page.count_label.text() != before_count or not page.warnings_only.isChecked():
        raise RuntimeError("导出操作修改了筛选状态")

    exported = out_dir / "filtered_export.log"
    exported.write_bytes(data)
    window.raise_()
    window.activateWindow()
    _process(app)
    screenshot = out_dir / "log_export_result.png"
    pixmap = app.primaryScreen().grabWindow(window.winId())
    if not pixmap.save(str(screenshot)):
        raise RuntimeError("日志导出结果截图保存失败")

    payload = {
        "source_path": str(source),
        "export_path": str(exported),
        "written": report["written"],
        "bytes": report["bytes"],
        "sha256": report["sha256"],
        "warnings_only": report["warnings_only"],
        "info_excluded": True,
        "records_unchanged": True,
        "view_unchanged": True,
        "filter_unchanged": True,
        "screenshot": str(screenshot),
        "screenshot_bytes": screenshot.stat().st_size,
        "real_game_connected": False,
        "keyboard_mouse_input_sent_to_game": False,
    }
    (out_dir / "log_export_report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        import traceback

        traceback.print_exc()
        raise SystemExit(1)
