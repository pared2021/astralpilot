"""已复核真实拒绝帧导入测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from scripts import import_reviewed_target_rejection as importer


def make_manifest(root: Path):
    frame = root / "frame.png"
    assert cv2.imwrite(str(frame), np.full((1080, 1920, 3), 70, dtype=np.uint8))
    manifest = {
        "schema_version": 1,
        "mode": "real_target_rejection_review",
        "records": [{
            "sha256": hashlib.sha256(frame.read_bytes()).hexdigest(),
            "status": "reviewed",
            "reviewed": True,
            "human_label": "dialog",
            "reviewer": "tester",
            "review_note": "对话界面",
            "reviewed_at": "2026-11-26T00:00:00+00:00",
            "frame_path": str(frame.resolve()),
            "screen_id": "unknown",
            "known": False,
            "confidence": 0.3,
            "coverage_counted": False,
            "dataset_imported": False,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
        }],
    }
    path = root / "review_manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    return frame, path, hashlib.sha256(frame.read_bytes()).hexdigest()


def run_import(root: Path, manifest: Path, sha256: str):
    return importer.import_reviewed_rejection(
        manifest,
        sha256=sha256,
        corpus_dir=root / "corpus",
        jsonl_path=root / "labels.jsonl",
        dataset_dir=root / "dataset",
        out_report_path=root / "import_report.json",
    )


def test_reviewed_frame_publishes_corpus_jsonl_and_dataset(tmp_path):
    _, manifest, sha = make_manifest(tmp_path)

    result = run_import(tmp_path, manifest, sha)

    assert result["label"] == "dialog"
    assert result["dataset"]["imported"] == 1
    assert result["dataset"]["dataset_check"]["loadable"] is True
    assert result["coverage_scope"] == "extended_real_corpus"
    record = json.loads((tmp_path / "labels.jsonl").read_text(encoding="utf-8"))
    assert record["teacher"] == "reviewed_target_rejection"
    assert record["meta"]["reviewer"] == "tester"
    assert record["meta"]["fixture"] is False
    saved = json.loads(manifest.read_text(encoding="utf-8"))["records"][0]
    assert saved["dataset_imported"] is True
    assert saved["coverage_counted"] is False


def test_pending_review_is_rejected_before_publishing(tmp_path):
    _, manifest, sha = make_manifest(tmp_path)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["records"][0]["status"] = "pending_review"
    manifest.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ValueError, match="reviewed"):
        run_import(tmp_path, manifest, sha)

    assert not (tmp_path / "corpus").exists()
    assert not (tmp_path / "dataset").exists()


def test_frame_hash_mismatch_is_rejected(tmp_path):
    frame, manifest, sha = make_manifest(tmp_path)
    frame.write_bytes(frame.read_bytes() + b"tampered")

    with pytest.raises(ValueError, match="SHA-256"):
        run_import(tmp_path, manifest, sha)


def test_input_behavior_is_rejected(tmp_path):
    _, manifest, sha = make_manifest(tmp_path)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["records"][0]["input_controller_created"] = True
    manifest.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ValueError, match="输入行为"):
        run_import(tmp_path, manifest, sha)


def test_invalid_review_label_is_rejected(tmp_path):
    _, manifest, sha = make_manifest(tmp_path)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["records"][0]["human_label"] = "bad label"
    manifest.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ValueError, match="标签无效"):
        run_import(tmp_path, manifest, sha)


def test_repeating_import_is_idempotent(tmp_path):
    _, manifest, sha = make_manifest(tmp_path)
    run_import(tmp_path, manifest, sha)

    result = run_import(tmp_path, manifest, sha)

    assert result["already_imported"] is True


def test_nonempty_dataset_is_rejected_before_publishing(tmp_path):
    _, manifest, sha = make_manifest(tmp_path)
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    (dataset / "keep.txt").write_text("keep", encoding="utf-8")

    with pytest.raises(ValueError, match="非空"):
        run_import(tmp_path, manifest, sha)

    assert not (tmp_path / "corpus").exists()
    assert (dataset / "keep.txt").read_text(encoding="utf-8") == "keep"
