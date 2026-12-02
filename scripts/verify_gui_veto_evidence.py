"""offscreen GUI 验证真实感知报告中的 veto 明细；不连接游戏、不发送输入。"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="GUI veto 明细真实报告验证")
    parser.add_argument("--perception-report", required=True)
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args(argv)
    if not Path(args.perception_report).is_file():
        parser.error("感知报告不存在")
    return args


def _process(app, frames: int = 10) -> None:
    for _ in range(frames):
        app.processEvents()
        time.sleep(0.02)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from astralpilot.core.encoding import ensure_utf8_stdio
    ensure_utf8_stdio()

    from astralpilot.gui.app import create_app
    from astralpilot.gui.context import GuiContext

    source = Path(args.perception_report).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    report = json.loads(source.read_text(encoding="utf-8"))
    result = report.get("perception")
    if not isinstance(result, dict):
        raise RuntimeError("报告缺少 perception")
    image_path = Path(str(report.get("preflight", {}).get("path") or result.get("image_path") or ""))
    if not image_path.is_file():
        raise RuntimeError(f"感知图片不存在：{image_path}")
    vetoed = result.get("vetoed")
    if not isinstance(vetoed, list) or not vetoed:
        raise RuntimeError("报告没有 veto 明细")

    app, window = create_app(GuiContext())
    window.resize(1400, 900)
    window.show()

    window.switch_to_index(2)
    diagnostic = window.diagnostic
    diagnostic.image_path = image_path
    diagnostic.path_label.setText(str(image_path))
    diagnostic._on_done(result)
    _process(app)
    diagnostic_page_ok = diagnostic.grab().save(str(out_dir / "diagnostic_page.png"))
    diagnostic_window_ok = window.grab().save(str(out_dir / "diagnostic_window.png"))

    window.switch_to_index(8)
    target = window.target_capture
    attempt = dict(result)
    attempt.update({
        "path": str(image_path),
        "semantic_match": False,
        "semantic_matches": {},
        "matched_target": "",
        "matched_keywords": [],
        "elapsed_ms": result.get("wall_ms"),
    })
    target._on_capture_done({
        "exit_code": 1,
        "report": {
            "captured": False,
            "stop_reason": "attempt_limit",
            "attempts": [attempt],
        },
    })
    _process(app)
    target_page_ok = target.grab().save(str(out_dir / "target_capture_page.png"))
    target_window_ok = window.grab().save(str(out_dir / "target_capture_window.png"))

    summary = {
        "schema_version": 1,
        "mode": "offscreen_gui_veto_evidence",
        "perception_report": str(source),
        "image_path": str(image_path),
        "screen_id": result.get("screen_id"),
        "known": result.get("known"),
        "veto_count": len(vetoed),
        "diagnostic_veto_label": diagnostic.veto_label.text(),
        "target_veto_label": target.veto_label.text(),
        "diagnostic_screenshot": str(out_dir / "diagnostic_page.png"),
        "diagnostic_window_screenshot": str(out_dir / "diagnostic_window.png"),
        "target_screenshot": str(out_dir / "target_capture_page.png"),
        "target_window_screenshot": str(out_dir / "target_capture_window.png"),
        "screenshots_saved": all([
            diagnostic_page_ok, diagnostic_window_ok, target_page_ok, target_window_ok,
        ]),
        "input_controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
    }
    (out_dir / "report.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    window.close()
    app.processEvents()
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    labels_ok = all(
        "OCR排斥组" in summary[key]
        for key in ("diagnostic_veto_label", "target_veto_label")
    )
    return 0 if summary["screenshots_saved"] and labels_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
