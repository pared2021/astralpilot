"""真实拒绝帧人工复核落盘测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import review_real_target_rejection as reviewer


SHA = "a" * 64


def make_manifest(root: Path):
    manifest = {
        "schema_version": 1,
        "mode": "real_target_rejection_review",
        "records": [{
            "sha256": SHA,
            "status": "pending_review",
            "reviewed": False,
            "human_label": None,
            "coverage_counted": False,
            "dataset_imported": False,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
            "ocr_texts": ["Enter", "旁听"],
        }],
    }
    path = root / "review_manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    return path


def test_review_persists_label_without_publishing_dataset(tmp_path):
    manifest = make_manifest(tmp_path)

    result = reviewer.review_target_rejection(
        manifest, sha256=SHA, label="dialog", reviewer="tester", note="对话界面",
    )

    assert result["status"] == "reviewed"
    assert result["already_reviewed"] is False
    assert result["dataset_imported"] is False
    saved = json.loads(manifest.read_text(encoding="utf-8"))["records"][0]
    assert saved["human_label"] == "dialog"
    assert saved["reviewer"] == "tester"
    assert saved["review_note"] == "对话界面"
    assert saved["reviewed"] is True
    assert saved["coverage_counted"] is False
    assert saved["dataset_imported"] is False
    assert saved["ocr_texts"] == ["Enter", "旁听"]


def test_invalid_label_is_rejected_without_write(tmp_path):
    manifest = make_manifest(tmp_path)
    before = manifest.read_bytes()

    with pytest.raises(ValueError, match="label"):
        reviewer.review_target_rejection(
            manifest, sha256=SHA, label="bad label", reviewer="tester",
        )

    assert manifest.read_bytes() == before


def test_unknown_sha_is_rejected(tmp_path):
    manifest = make_manifest(tmp_path)

    with pytest.raises(ValueError, match="不存在"):
        reviewer.review_target_rejection(
            manifest, sha256="b" * 64, label="dialog", reviewer="tester",
        )


def test_reviewed_label_cannot_be_overwritten(tmp_path):
    manifest = make_manifest(tmp_path)
    reviewer.review_target_rejection(
        manifest, sha256=SHA, label="dialog", reviewer="tester",
    )

    with pytest.raises(ValueError, match="拒绝覆盖"):
        reviewer.review_target_rejection(
            manifest, sha256=SHA, label="world", reviewer="tester",
        )


def test_repeating_same_review_is_idempotent(tmp_path):
    manifest = make_manifest(tmp_path)
    reviewer.review_target_rejection(
        manifest, sha256=SHA, label="dialog", reviewer="tester",
    )

    result = reviewer.review_target_rejection(
        manifest, sha256=SHA, label="dialog", reviewer="tester",
    )

    assert result["already_reviewed"] is True
