"""在可见 GUI 中验证设置草稿、撤销和统一保存。"""

from __future__ import annotations

import argparse
import atexit
import json
import logging
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()


def _process(app, count: int = 8) -> None:
    for _ in range(count):
        app.processEvents()
        time.sleep(0.02)


def _screenshot(app, window, page, button, path: Path) -> None:
    from PySide6.QtCore import QPoint

    window.raise_()
    window.activateWindow()
    y = button.mapTo(page.body, QPoint(0, 0)).y()
    page.verticalScrollBar().setValue(max(0, y - 80))
    _process(app)
    pixmap = app.primaryScreen().grabWindow(window.winId())
    if not pixmap.save(str(path)):
        raise RuntimeError(f"设置页截图保存失败：{path}")


def main() -> int:
    parser = argparse.ArgumentParser(description="验证 GUI 设置草稿与批量保存")
    parser.add_argument("--out-dir", default="data/reports/iteration106_preflight_settings")
    args = parser.parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    config_path = out_dir / "config.yaml"
    config_path.unlink(missing_ok=True)

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from astralpilot.core.config import Config
    from astralpilot.gui.app import create_app
    from astralpilot.gui.context import GuiContext

    ctx = GuiContext()
    cfg = Config({
        "capture": {"backend": "printwindow", "background": True, "fps_limit": 20},
        "game": {"preflight_wait_seconds": 5.0, "preflight_interval_seconds": 0.5,
                 "preflight_capture_attempts": 3},
        "safety": {"guard_enabled": True, "guard_grace_seconds": 2.5,
                   "require_foreground": True},
        "app": {"log_level": "WARNING"},
    }, path=config_path)
    ctx.cfg = cfg
    old_level = logging.getLogger("astralpilot").level
    app, window = create_app(ctx)
    window.resize(1360, 900)
    window.showNormal()
    window.raise_()
    window.activateWindow()
    window.switch_to_index(6)
    page = window.settings
    cleanup_state = {"done": False}

    def cleanup() -> None:
        if cleanup_state["done"]:
            return
        cleanup_state["done"] = True
        logging.getLogger("astralpilot").setLevel(old_level)
        window.close()
        app.quit()
        app.processEvents()
        ctx.store.close()

    atexit.register(cleanup)
    _process(app)
    if page._dirty or page.btn_save.isEnabled() or page.btn_revert.isEnabled():
        raise RuntimeError("设置页初始状态不是干净的")
    if config_path.exists():
        raise RuntimeError("设置页初始化意外写入配置文件")
    _screenshot(app, window, page, page.btn_save, out_dir / "settings_initial.png")

    page.cap_backend.setCurrentIndex(page.cap_backend.findData("mss"))
    page.cap_fps.setValue(24)
    page.preflight_wait.setValue(2.5)
    page.preflight_interval.setValue(0.2)
    page.preflight_attempts.setValue(4)
    page.guard_grace.setValue(3.5)
    page.log_level.setCurrentIndex(page.log_level.findData("ERROR"))
    _process(app)
    if not page._dirty or not page.btn_save.isEnabled() or not page.btn_revert.isEnabled():
        raise RuntimeError("修改设置后未显示未保存状态")
    if "未保存" not in page.save_hint.text():
        raise RuntimeError("未保存提示文案缺失")
    if cfg.get("capture.backend") != "printwindow" or cfg.get("capture.fps_limit") != 20:
        raise RuntimeError("保存前设置已写入内存配置")
    if cfg.get("game.preflight_wait_seconds") != 5.0 or cfg.get("game.preflight_capture_attempts") != 3:
        raise RuntimeError("保存前预检参数已写入内存配置")
    if config_path.exists():
        raise RuntimeError("保存前设置已写入磁盘")
    _screenshot(app, window, page, page.btn_save, out_dir / "settings_dirty.png")
    _screenshot(app, window, page, page.preflight_wait, out_dir / "settings_preflight.png")

    QTest.mouseClick(page.btn_revert, Qt.LeftButton)
    _process(app)
    if page._dirty or page.cap_backend.currentData() != "printwindow" or page.cap_fps.value() != 20:
        raise RuntimeError("撤销修改后未恢复原值")
    if page.guard_grace.value() != 2.5 or page.log_level.currentData() != "WARNING":
        raise RuntimeError("撤销修改未覆盖全部设置项")
    if page.preflight_wait.value() != 5.0 or page.preflight_interval.value() != 0.5:
        raise RuntimeError("撤销修改未恢复预检时间参数")
    if page.preflight_attempts.value() != 3:
        raise RuntimeError("撤销修改未恢复预检抓帧次数")
    if config_path.exists():
        raise RuntimeError("撤销修改意外写入配置文件")
    _screenshot(app, window, page, page.btn_save, out_dir / "settings_reverted.png")

    page.cap_backend.setCurrentIndex(page.cap_backend.findData("mss"))
    page.cap_fps.setValue(24)
    page.preflight_wait.setValue(2.5)
    page.preflight_interval.setValue(0.2)
    page.preflight_attempts.setValue(4)
    page.guard_grace.setValue(3.5)
    page.log_level.setCurrentIndex(page.log_level.findData("ERROR"))
    _process(app)
    QTest.mouseClick(page.btn_save, Qt.LeftButton)
    _process(app)
    if not config_path.exists():
        raise RuntimeError("点击保存设置后配置文件未生成")
    saved = Config.load(config_path)
    expected = {
        "capture.backend": "mss",
        "capture.fps_limit": 24,
        "game.preflight_wait_seconds": 2.5,
        "game.preflight_interval_seconds": 0.2,
        "game.preflight_capture_attempts": 4,
        "safety.guard_grace_seconds": 3.5,
        "app.log_level": "ERROR",
    }
    for key, value in expected.items():
        if saved.get(key) != value:
            raise RuntimeError(f"保存后的配置 {key}={saved.get(key)!r}，期望 {value!r}")
    if page._dirty or page.btn_save.isEnabled() or page.btn_revert.isEnabled():
        raise RuntimeError("保存成功后未清除草稿状态")
    _screenshot(app, window, page, page.btn_save, out_dir / "settings_saved.png")

    payload = {
        "initial_clean": True,
        "dirty_visible": True,
        "memory_unchanged_before_save": True,
        "disk_unchanged_before_save": True,
        "revert_restored_all_values": True,
        "revert_did_not_write": True,
        "saved_values": expected,
        "preflight_settings_verified": True,
        "saved_clean": True,
        "config_path": str(config_path),
        "config_bytes": config_path.stat().st_size,
        "screenshots": {
            "initial": str(out_dir / "settings_initial.png"),
            "dirty": str(out_dir / "settings_dirty.png"),
            "preflight": str(out_dir / "settings_preflight.png"),
            "reverted": str(out_dir / "settings_reverted.png"),
            "saved": str(out_dir / "settings_saved.png"),
        },
        "real_game_connected": False,
        "keyboard_mouse_input_sent_to_game": False,
    }
    (out_dir / "settings_draft_report.json").write_text(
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
