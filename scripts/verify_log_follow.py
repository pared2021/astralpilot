"""在可见 GUI 中验证日志自动滚动暂停与恢复。"""

from __future__ import annotations

import argparse
import atexit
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


def _screenshot(app, window, path: Path) -> None:
    window.raise_()
    window.activateWindow()
    _process(app)
    pixmap = app.primaryScreen().grabWindow(window.winId())
    if not pixmap.save(str(path)):
        raise RuntimeError(f"日志页截图保存失败：{path}")


def main() -> int:
    parser = argparse.ArgumentParser(description="验证 GUI 日志自动滚动")
    parser.add_argument("--out-dir", default="data/reports/iteration73_log_follow")
    args = parser.parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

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
    for index in range(120):
        level = "ERROR" if index % 17 == 0 else ("WARNING" if index % 7 == 0 else "INFO")
        page._on_bus_log({"level": level, "message": f"练习日志 {index:03d}"})
    _process(app)
    scrollbar = page.view.verticalScrollBar()
    if scrollbar.maximum() <= 0 or scrollbar.value() != scrollbar.maximum():
        raise RuntimeError("初始日志没有自动滚动到最新")
    if page.follow_status.text() != "自动滚动中":
        raise RuntimeError("初始自动滚动状态文案不正确")
    _screenshot(app, window, out_dir / "log_following.png")

    scrollbar.setValue(0)
    _process(app)
    if not page._paused_by_user or page.follow_status.text() != "已暂停，正在回看":
        raise RuntimeError("向上滚动后没有暂停自动跟随")
    paused_value = scrollbar.value()
    for index in range(20):
        page._on_bus_log({"level": "INFO", "message": f"回看期间新增 {index:03d}"})
    _process(app)
    if scrollbar.value() != paused_value:
        raise RuntimeError("回看期间新增日志导致滚动位置跳变")
    if page.count_label.text() != "显示 140 条":
        raise RuntimeError("回看期间新日志未继续收集")
    _screenshot(app, window, out_dir / "log_paused.png")

    QTest.mouseClick(page.btn_latest, Qt.LeftButton)
    _process(app)
    if scrollbar.value() != scrollbar.maximum() or page._paused_by_user:
        raise RuntimeError("点击回到最新后未恢复自动滚动")
    if page.follow_status.text() != "自动滚动中":
        raise RuntimeError("恢复后的自动滚动状态文案不正确")
    _screenshot(app, window, out_dir / "log_resumed.png")

    page.auto_follow.setChecked(False)
    _process(app)
    disabled_value = scrollbar.value()
    page._on_bus_log({"level": "ERROR", "message": "关闭跟随后新增"})
    _process(app)
    if scrollbar.value() != disabled_value or page.follow_status.text() != "自动滚动已关闭":
        raise RuntimeError("关闭自动滚动开关后仍发生跟随")
    page.auto_follow.setChecked(True)
    _process(app)
    if scrollbar.value() != scrollbar.maximum():
        raise RuntimeError("重新打开自动滚动后未回到最新")

    payload = {
        "record_count": len(page._records),
        "initial_at_bottom": True,
        "scroll_up_paused": True,
        "paused_value": paused_value,
        "new_records_while_paused": 20,
        "position_unchanged_while_paused": True,
        "latest_button_resumed": True,
        "switch_disable_verified": True,
        "final_at_bottom": True,
        "screenshots": {
            "following": str(out_dir / "log_following.png"),
            "paused": str(out_dir / "log_paused.png"),
            "resumed": str(out_dir / "log_resumed.png"),
        },
        "real_game_connected": False,
        "keyboard_mouse_input_sent_to_game": False,
    }
    (out_dir / "log_follow_report.json").write_text(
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
