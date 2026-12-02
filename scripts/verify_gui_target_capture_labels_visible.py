"""可见窗口验证目标采集下拉框包含三类缺失标签；不连接游戏、不发送输入。"""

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
    from astralpilot.core.encoding import ensure_utf8_stdio
    ensure_utf8_stdio()

    from PySide6.QtGui import QAction

    from astralpilot.gui.app import create_app
    from astralpilot.gui.context import GuiContext

    out_dir = ROOT / "data/reports/gui_target_capture_labels_visible"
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
    page.target_combo.setMinimumWidth(220)
    results = []
    for label in ("daily_reward", "mail", "sign_in"):
        assert page.select_target(label), f"GUI 目标不存在：{label}"
        page.ensureWidgetVisible(page.target_combo)
        page.target_combo.setFocus()
        for _ in range(4):
            app.processEvents()
            time.sleep(0.02)
        path = out_dir / f"{label}_menu.png"
        menu = page.target_combo._createComboMenu()
        for item in page.target_combo.items:
            menu.addAction(QAction(item.icon, item.text))
        menu.setDefaultAction(menu.actions()[page.target_combo.currentIndex()])
        menu.adjustSize()
        menu.show()
        for _ in range(4):
            app.processEvents()
            time.sleep(0.02)
        saved = menu.grab().save(str(path))
        menu.close()
        results.append({
            "label": label,
            "selected": page._target_label(),
            "screenshot": str(path),
            "screenshot_saved": saved,
            "screenshot_sha256": hashlib.sha256(path.read_bytes()).hexdigest() if saved else "",
        })

    report = {
        "schema_version": 1,
        "mode": "visible_mock_gui_target_labels",
        "targets": results,
        "all_targets_selectable": all(item["selected"] == item["label"] for item in results),
        "all_screenshots_saved": all(item["screenshot_saved"] for item in results),
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "dataset_imported": False,
        "model_trained": False,
    }
    (out_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    window.close()
    app.processEvents()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["all_targets_selectable"] and report["all_screenshots_saved"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
