"""历史真实帧指南页候选只读审计测试。"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from astralpilot.core.types import OcrHit, Rect
from scripts import audit_guide_page_frames as audit


def write_image(path: Path, value: int = 20) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = np.full((1080, 1920, 3), value, dtype=np.uint8)
    ok, encoded = cv2.imencode(".png", image)
    assert ok
    path.write_bytes(encoded.tobytes())
    return path


def hit(text: str, score: float = 0.99, rect: tuple[int, int, int, int] = (10, 10, 100, 30)):
    return OcrHit(text, Rect(*rect), score)


def test_guide_title_and_daily_term_are_strong():
    result = audit.classify_guide_page([
        {"text": "星际和平指南", "score": 0.99, "rect": [10, 10, 100, 30]},
        {"text": "每日实训", "score": 0.98, "rect": [10, 50, 100, 30]},
    ])

    assert result["status"] == "strong"
    assert result["matched_groups"] == ["星际和平指南+每日实训"]
    assert result["guide_title_score"] == 0.99


def test_guide_title_alone_is_semantic_only():
    result = audit.classify_guide_page([
        {"text": "星际和平指南", "score": 0.99, "rect": [10, 10, 100, 30]},
    ])

    assert result["status"] == "semantic_only"
    assert result["matched_groups"] == []


def test_daily_pair_without_title_is_semantic_only():
    result = audit.classify_guide_page([
        {"text": "每日实训", "score": 0.99, "rect": [10, 10, 100, 30]},
        {"text": "活跃度", "score": 0.98, "rect": [10, 50, 100, 30]},
    ])

    assert result["status"] == "semantic_only"
    assert result["matched_groups"] == ["每日实训+活跃度"]


def test_phone_menu_daily_button_alone_is_rejected():
    result = audit.classify_guide_page([
        {"text": "指南", "score": 0.99, "rect": [10, 10, 100, 30]},
        {"text": "每日实训", "score": 0.98, "rect": [10, 50, 100, 30]},
        {"text": "任务", "score": 0.97, "rect": [10, 90, 100, 30]},
    ])

    assert result["status"] == "rejected"


def test_low_score_title_is_rejected():
    result = audit.classify_guide_page([
        {"text": "星际和平指南", "score": 0.79, "rect": [10, 10, 100, 30]},
        {"text": "每日实训", "score": 0.99, "rect": [10, 50, 100, 30]},
    ])

    assert result["status"] == "rejected"
    assert result["guide_title_score"] == 0.0


def test_audit_deduplicates_and_preserves_ocr_evidence(tmp_path):
    write_image(tmp_path / "real" / "before.png", 20)
    write_image(tmp_path / "real" / "after.png", 20)
    write_image(tmp_path / "real" / "capture.png", 40)

    def recognize(frame):
        if float(frame.logical.mean()) < 30:
            return [hit("星际和平指南"), hit("每日实训", 0.98)]
        return [hit("任务"), hit("全部任务")]

    report = audit.audit_frames([tmp_path], recognize_fn=recognize)

    assert report["files_seen"] == 3
    assert report["unique_frames_seen"] == 2
    assert report["duplicate_frames"] == 1
    assert report["frames_audited"] == 2
    assert report["counts"] == {"strong": 1, "semantic_only": 0, "rejected": 1}
    assert report["gate"] == {"has_strong_candidate": True, "passed": True}
    assert len(report["candidates"][0]["paths"]) == 2
    assert report["frames"][0]["ocr"][0]["text"] == "星际和平指南"
    assert report["input_controller_created"] is False
    assert report["keyboard_mouse_input_sent_to_game"] is False
    assert report["coverage_counted"] is False


def test_invalid_frame_is_reported_without_aborting(tmp_path):
    write_image(tmp_path / "real" / "before.png")
    (tmp_path / "real" / "capture.png").write_bytes(b"not an image")

    report = audit.audit_frames(
        [tmp_path],
        recognize_fn=lambda frame: [hit("星际和平指南"), hit("每日实训")],
    )

    assert report["frames_audited"] == 1
    assert len(report["invalid_frames"]) == 1
    assert report["invalid_frames"][0]["error_type"] == "ValueError"
    assert report["audit_passed"] is False


def test_source_report_inputs_are_loaded(tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    report = tmp_path / "source.json"
    report.write_text(json.dumps({
        "inputs": [str(first), str(second), str(first)],
    }), encoding="utf-8")

    assert audit.load_source_inputs([report]) == [str(first), str(second)]


def test_cli_writes_report_and_prints_summary(tmp_path, monkeypatch, capsys):
    write_image(tmp_path / "real" / "before.png")
    output = tmp_path / "guide.json"

    def fake_audit(inputs, **kwargs):
        return {
            "audit_passed": True,
            "files_seen": 1,
            "unique_frames_seen": 1,
            "frames_audited": 1,
            "invalid_frames": [],
            "counts": {"strong": 0, "semantic_only": 0, "rejected": 1},
            "candidates": [],
            "gate": {"has_strong_candidate": False, "passed": False},
            "wall_ms": 1.0,
            "ocr_calls": 1,
        }

    monkeypatch.setattr(audit, "audit_frames", fake_audit)
    code = audit.main(["--root", str(tmp_path / "real"), "--out", str(output)])

    saved = json.loads(output.read_text(encoding="utf-8"))
    summary = json.loads(capsys.readouterr().out)
    assert code == 0
    assert saved["audit_passed"] is True
    assert summary["candidate_count"] == 0
    assert summary["input_controller_created"] is False
    assert summary["coverage_counted"] is False


def test_cli_error_output_has_complete_safety_flags(tmp_path, monkeypatch, capsys):
    def fail(inputs, **kwargs):
        raise ValueError("forced failure")

    monkeypatch.setattr(audit, "audit_frames", fail)
    code = audit.main(["--root", str(tmp_path), "--out", str(tmp_path / "guide.json")])

    output = json.loads(capsys.readouterr().out)
    assert code == 1
    assert output["error"] == "forced failure"
    for key in (
        "game_window_connected",
        "input_controller_created",
        "keyboard_mouse_input_sent_to_game",
        "model_trained",
        "coverage_counted",
        "dataset_imported",
    ):
        assert output[key] is False


def test_invalid_arguments_are_rejected():
    with pytest.raises(SystemExit):
        audit.parse_args(["--root", "unused", "--out", "unused.json", "--max-frames", "0"])
    with pytest.raises(SystemExit):
        audit.parse_args(["--root", "unused", "--out", "unused.json", "--min-ocr-score", "1.1"])


def test_classifier_rejects_invalid_threshold():
    with pytest.raises(ValueError, match="min_ocr_score"):
        audit.classify_guide_page([], min_ocr_score=1.1)


def test_ocr_item_conversion_keeps_rect_and_score():
    items = audit._ocr_items([hit("星际和平指南", 0.987654, (1, 2, 3, 4))])

    assert items == [{
        "text": "星际和平指南",
        "score": 0.98765,
        "rect": [1, 2, 3, 4],
    }]
