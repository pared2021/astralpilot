"""可见窗口验证三类候选复核；使用临时队列与内存决定，不写真实复核文件。"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _write_queue(root: Path) -> tuple[Path, list[dict]]:
    frames = root / "frames"
    frames.mkdir(parents=True)
    groups = {
        "daily_reward": ["实训奖励+确认"],
        "mail": ["邮件+一键领取"],
        "sign_in": ["每日签到"],
    }
    texts = {
        "daily_reward": ["实训奖励", "确认"],
        "mail": ["邮件", "一键领取"],
        "sign_in": ["每日签到"],
    }
    records = []
    for index, label in enumerate(groups, start=1):
        frame = frames / f"{label}.png"
        assert cv2.imwrite(str(frame), np.full((180, 320, 3), index * 60, dtype=np.uint8))
        digest = hashlib.sha256(frame.read_bytes()).hexdigest()
        records.append({
            "sha256": digest,
            "proposed_label": label,
            "candidate_status": "strong",
            "review_status": "pending_review",
            "reviewed": False,
            "human_label": None,
            "reviewer": None,
            "review_note": "",
            "reviewed_at": None,
            "screen_id": label,
            "known": True,
            "confidence": 0.93,
            "width": 320,
            "height": 180,
            "matched_groups": groups[label],
            "ocr_texts": texts[label],
            "ocr_evidence": [
                {"text": text, "score": 0.99 - position * 0.01,
                 "rect": [10 + position * 60, 10, 50, 20]}
                for position, text in enumerate(texts[label])
            ],
            "nn": {"known": True, "ood_score": 0.12, "labels": {label: 0.93}},
            "templates": [{"template_id": f"real/{label}/title", "score": 0.96,
                           "rect": [10, 10, 80, 30]}],
            "sources": {"ocr": 0.95, "ocr_semantic": True, "nn": 0.93},
            "perception_wall_ms": 12.5,
            "game_window_connected": False,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
            "model_trained": False,
            "coverage_counted": False,
            "dataset_imported": False,
            "source_report": str(root / "source_report.json"),
            "source_report_sha256": "c" * 64,
            "source_path": str(frame),
            "frame_path": str(frame),
            "queued_at": "2026-11-28T00:00:00+00:00",
        })
    manifest = root / "review_manifest.json"
    manifest.write_text(json.dumps({
        "schema_version": 1,
        "mode": "audited_candidate_review",
        "source_report": str(root / "source_report.json"),
        "source_report_sha256": "c" * 64,
        "records": records,
    }, ensure_ascii=False), encoding="utf-8")
    return manifest, records


def main() -> int:
    os.environ.pop("QT_QPA_PLATFORM", None)
    from PySide6.QtCore import QPoint

    from astralpilot.core.encoding import ensure_utf8_stdio
    ensure_utf8_stdio()

    from astralpilot.gui.app import create_app
    from astralpilot.gui.candidate_review import load_candidate_queue
    from astralpilot.gui.context import GuiContext

    out_dir = ROOT / "data/reports/gui_candidate_review_labels_visible"
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest, records = _write_queue(out_dir / "queue")
    ctx = GuiContext()
    ctx.mode = "mock"
    ctx.ensure_mock_env("daily")
    app, window = create_app(ctx)
    window.show()
    window.switch_to_index(9)
    for _ in range(8):
        app.processEvents()
        time.sleep(0.02)

    page = window.audited_candidates
    payload = load_candidate_queue(manifest)
    page._on_load_done(payload)
    results = []
    for index, record in enumerate(records):
        label = record["proposed_label"]
        assert page.select_candidate(record["sha256"])
        for _ in range(4):
            app.processEvents()
            time.sleep(0.02)
        evidence = page.evidence.toPlainText()
        assert f"proposed_label: {label}" in evidence
        assert record["ocr_texts"][0] in evidence
        assert page.preview.pixmap() is not None and not page.preview.pixmap().isNull()

        decision = "accept" if index != 1 else "reject"
        page.reviewer_edit.setText("visible-test-reviewer")
        page.label_edit.setText(label)
        page.decision_combo.setCurrentIndex(page.decision_combo.findData(decision))
        page._on_review_done({
            "sha256": record["sha256"],
            "decision": decision,
            "review_status": "reviewed" if decision == "accept" else "rejected",
            "human_label": label,
            "reviewer": "visible-test-reviewer",
            "decision_sha256": f"{index + 1}" * 64,
            "queue_manifest": page.queue["manifest"],
            "queue_manifest_sha256": page.queue["manifest_sha256"],
            "queue_manifest_unchanged": True,
            "coverage_counted": False,
            "dataset_imported": False,
            "model_trained": False,
            "game_window_connected": False,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
        })
        for _ in range(4):
            app.processEvents()
            time.sleep(0.02)
        evidence_y = page.evidence.mapTo(page.body, QPoint(0, 0)).y()
        page.verticalScrollBar().setValue(max(0, evidence_y - 30))
        app.processEvents()
        screenshot = out_dir / f"{label}.png"
        saved = page.grab().save(str(screenshot))
        results.append({
            "label": label,
            "decision": decision,
            "evidence_has_label": f"proposed_label: {label}" in evidence,
            "evidence_has_ocr": record["ocr_texts"][0] in evidence,
            "review_enabled": page.btn_review.isEnabled(),
            "import_enabled": page.btn_import.isEnabled(),
            "screenshot": str(screenshot),
            "screenshot_saved": saved,
            "screenshot_sha256": hashlib.sha256(screenshot.read_bytes()).hexdigest(),
        })

    report = {
        "schema_version": 1,
        "mode": "visible_mock_gui_candidate_review",
        "candidate_count": page.candidate_list.count(),
        "results": results,
        "all_labels_verified": {item["label"] for item in results} == {"daily_reward", "mail", "sign_in"},
        "all_screenshots_saved": all(item["screenshot_saved"] for item in results),
        "review_files_written": False,
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "dataset_imported": False,
        "model_trained": False,
    }
    (out_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    window.close()
    app.processEvents()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["all_labels_verified"] and report["all_screenshots_saved"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
