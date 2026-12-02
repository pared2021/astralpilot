"""真实目标捕获拒绝帧复核队列测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scripts import queue_real_target_rejections as queuer


def make_report(root: Path, *, duplicate: bool = False):
    frames = []
    for index, payload in enumerate((b"frame-one", b"frame-two"), start=1):
        path = root / f"frame_{index}.png"
        path.write_bytes(payload)
        frames.append({
            "attempt": index,
            "path": str(path.resolve()),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "screen_id": "unknown",
            "known": False,
            "semantic_match": False,
            "confidence": 0.3,
            "ocr_texts": [f"text-{index}"],
            "nn": {"known": False, "ood_score": 0.9},
        })
    if duplicate:
        frames[1] = dict(frames[0], attempt=2)
    report = {
        "mode": "read_only_target_capture",
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "target_labels": ["login", "main_menu"],
        "attempts": frames,
    }
    report_path = root / "target_capture_report.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    return report_path, report


def test_rejections_are_queued_without_corpus_or_dataset(tmp_path):
    report_path, _ = make_report(tmp_path)
    out = tmp_path / "review"

    result = queuer.queue_target_rejections(report_path, out)

    assert result["added"] == 2
    assert result["rejected_frames_seen"] == 2
    assert result["pending_review"] == 2
    assert result["coverage_counted"] is False
    assert result["dataset_imported"] is False
    manifest = json.loads((out / "review_manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["records"]) == 2
    assert all(item["status"] == "pending_review" for item in manifest["records"])
    assert all(item["human_label"] is None for item in manifest["records"])
    assert all(Path(item["frame_path"]).is_file() for item in manifest["records"])
    assert not (tmp_path / "corpus").exists()
    assert not (tmp_path / "dataset").exists()


def test_duplicate_frames_are_not_queued_twice(tmp_path):
    report_path, _ = make_report(tmp_path, duplicate=True)
    out = tmp_path / "review"

    first = queuer.queue_target_rejections(report_path, out)
    second = queuer.queue_target_rejections(report_path, out)

    assert first["added"] == 1
    assert first["duplicates"] == 1
    assert first["rejected_frames_seen"] == 2
    assert second["added"] == 0
    assert second["duplicates"] == 2
    manifest = json.loads((out / "review_manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["records"]) == 1


def test_hash_mismatch_is_rejected_before_queue_write(tmp_path):
    report_path, _ = make_report(tmp_path)
    (tmp_path / "frame_1.png").write_bytes(b"tampered")

    with pytest.raises(ValueError, match="SHA-256"):
        queuer.queue_target_rejections(report_path, tmp_path / "review")

    assert not (tmp_path / "review" / "review_manifest.json").exists()


def test_input_behavior_in_report_is_rejected(tmp_path):
    report_path, report = make_report(tmp_path)
    report["input_controller_created"] = True
    report_path.write_text(json.dumps(report), encoding="utf-8")

    with pytest.raises(ValueError, match="输入行为"):
        queuer.queue_target_rejections(report_path, tmp_path / "review")


def test_wrong_report_mode_is_rejected(tmp_path):
    report_path, report = make_report(tmp_path)
    report["mode"] = "fixture_sequence"
    report_path.write_text(json.dumps(report), encoding="utf-8")

    with pytest.raises(ValueError, match="read_only_target_capture"):
        queuer.queue_target_rejections(report_path, tmp_path / "review")
