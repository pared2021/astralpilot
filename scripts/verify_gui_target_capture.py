"""目标采集页 offscreen 验证：使用 mock 结果，不连接游戏、不发送输入。"""

from __future__ import annotations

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

    out_dir = ROOT / "data/reports/iteration158_gui_task_observer"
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
    page.target_combo.setCurrentIndex(page.target_combo.findData("mail"))
    fixture = ROOT / "data/reports/iteration76_real_checklist/fixtures/mail.png"
    page._on_capture_done({
        "exit_code": 0,
        "report": {
            "captured": True,
            "stop_reason": "target_observed",
            "capture": {"label": "mail"},
            "attempts": [{
                "path": str(fixture),
                "screen_id": "mail",
                "known": True,
                "confidence": 0.93,
                "semantic_match": True,
                "reason": "template and OCR agree",
                "sources": {"template": 1.0, "ocr": 0.9, "nn": 0.8},
                "candidates": [["mail", 0.93]],
                "nn": {
                    "labels": {"mail": 0.93, "phone_menu": 0.04},
                    "known": True,
                    "ood_score": 0.12,
                    "model_version": "test:model",
                },
                "model": {"ready": True},
                "timing": {"template": 1.0, "ocr": 2.0, "nn": 3.0},
                "elapsed_ms": 12.5,
            }],
        },
    })
    page._on_preflight_done({
        "passed": True,
        "errors": [],
        "corpus": {"duplicate_capture": False, "would_write_capture": True},
        "dataset": {"ready": True},
    })
    page._on_import_done({
        "dataset": {"imported": 1, "out": str(ROOT / "data/dataset_real_mail")},
        "capture": {"manifest_path": str(ROOT / "data/real_frames/manifest.json")},
    })
    page._on_observer_done({
        "complete": False,
        "stop_reason": "attempt_limit",
        "report_path": str(ROOT / "data/reports/gui_task_observation/task_observation_report.json"),
        "aggregate": {
            "screen_id": "main_menu",
            "progress": {},
            "required_completed": 1,
            "required_total": 10,
            "subgoals": [{"name": "回到主界面", "done": True}],
        },
    })
    for _ in range(8):
        app.processEvents()
        time.sleep(0.02)

    page_pixmap = page.grab()
    window_pixmap = window.grab()
    page_ok = page_pixmap.save(str(out_dir / "target_capture_page.png"))
    window_ok = window_pixmap.save(str(out_dir / "main_window.png"))
    report = {
        "schema_version": 1,
        "mode": "offscreen_mock_gui",
        "page_object_name": page.objectName(),
        "navigation_index": 8,
        "capture_state": page.summary["captured"].text(),
        "screen_id": page.summary["screen_id"].text(),
        "semantic": page.summary["semantic"].text(),
        "nn_known": page.summary["nn_known"].text(),
        "ood": page.summary["ood"].text(),
        "model": page.summary["model"].text(),
        "nn_detail": page.nn_detail_label.text(),
        "preflight_passed": bool(page.preflight_result and page.preflight_result.get("passed")),
        "preflight_label": page.preflight_label.text(),
        "import_enabled": page.btn_import.isEnabled(),
        "imported": page.imported,
        "observer_complete": page.observer_summary["complete"].text(),
        "observer_required": page.observer_summary["required"].text(),
        "observer_stop_reason": page.observer_summary["stop_reason"].text(),
        "observer_status": page.observer_status_label.text(),
        "status": page.status_label.text(),
        "page_screenshot": str(out_dir / "target_capture_page.png"),
        "window_screenshot": str(out_dir / "main_window.png"),
        "page_screenshot_saved": page_ok,
        "window_screenshot_saved": window_ok,
        "input_controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
    }
    (out_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    window.close()
    app.processEvents()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if page_ok and window_ok and page.imported else 1


if __name__ == "__main__":
    raise SystemExit(main())
