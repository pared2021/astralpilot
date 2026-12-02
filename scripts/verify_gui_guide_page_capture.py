"""offscreen 验证 GUI 目标采集页的 guide_page 只读选项；不连接游戏或发送输入。"""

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
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from astralpilot.core.encoding import ensure_utf8_stdio
    ensure_utf8_stdio()

    from astralpilot.gui.app import create_app
    from astralpilot.gui.context import GuiContext
    from scripts.capture_real_checklist import write_report

    out_dir = ROOT / "data/reports/iteration191_gui_guide_page_capture"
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
    labels = [page.target_combo.itemData(i) for i in range(page.target_combo.count())]
    page.target_combo.setCurrentIndex(page.target_combo.findData("guide_page"))
    fixture = ROOT / "data/reports/iteration190_guide_page_capture/synthetic_guide_positive.png"
    page._on_capture_done({
        "exit_code": 0,
        "report": {
            "captured": True,
            "stop_reason": "target_observed",
            "capture": {"label": "guide_page"},
            "attempts": [{
                "path": str(fixture),
                "screen_id": "guide_page",
                "known": True,
                "confidence": 0.892,
                "semantic_match": True,
                "reason": "ocr_semantic:['星际和平指南', '每日实训']",
                "sources": {"ocr": 1.0},
                "candidates": [["guide_page", 0.892]],
                "nn": {"labels": {}, "known": False, "ood_score": 0.0},
                "model": {"ready": True},
                "timing": {"ocr": 1.0},
                "elapsed_ms": 1.0,
            }],
        },
    })
    for _ in range(8):
        app.processEvents()
        time.sleep(0.02)

    page_pixmap = page.grab()
    window_pixmap = window.grab()
    page_path = out_dir / "target_capture_page.png"
    window_path = out_dir / "main_window.png"
    page_ok = page_pixmap.save(str(page_path))
    window_ok = window_pixmap.save(str(window_path))
    report = {
        "schema_version": 1,
        "mode": "offscreen_mock_gui_guide_page",
        "page_object_name": page.objectName(),
        "navigation_index": 8,
        "target_labels": labels,
        "selected_target": page._target_label(),
        "safety_title": page.safety_title.text(),
        "safety_label": page.safety_label.text(),
        "paths_label": page.paths_label.text(),
        "capture_state": page.summary["captured"].text(),
        "screen_id": page.summary["screen_id"].text(),
        "semantic": page.summary["semantic"].text(),
        "preflight_enabled": page.btn_preflight.isEnabled(),
        "import_enabled": page.btn_import.isEnabled(),
        "status": page.status_label.text(),
        "page_screenshot": str(page_path),
        "page_screenshot_sha256": hashlib.sha256(page_path.read_bytes()).hexdigest(),
        "window_screenshot": str(window_path),
        "window_screenshot_sha256": hashlib.sha256(window_path.read_bytes()).hexdigest(),
        "page_screenshot_saved": page_ok,
        "window_screenshot_saved": window_ok,
        "input_controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
        "coverage_counted": False,
        "dataset_imported": False,
    }
    write_report(out_dir / "report.json", report)
    window.close()
    app.processEvents()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    passed = (
        "guide_page" in labels
        and report["selected_target"] == "guide_page"
        and report["preflight_enabled"] is False
        and report["import_enabled"] is False
        and page_ok
        and window_ok
    )
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
