"""已复核审计候选受控导入测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from scripts import import_reviewed_audited_candidate as importer
from scripts import review_audited_candidate as reviewer


@pytest.fixture(autouse=True)
def use_temp_review_root(tmp_path, monkeypatch):
    monkeypatch.setattr(reviewer, "REVIEW_ROOT", tmp_path / "reviews")
    monkeypatch.setattr(importer, "IMPORT_LOCK", tmp_path / "import.lock")


def make_queue(root: Path, *, image_size=(1080, 1920)) -> tuple[Path, Path, str]:
    height, width = image_size
    queue_dir = root / "queue"
    frame = queue_dir / "frames" / "candidate.png"
    frame.parent.mkdir(parents=True)
    assert cv2.imwrite(str(frame), np.full((height, width, 3), 48, dtype=np.uint8))
    digest = hashlib.sha256(frame.read_bytes()).hexdigest()
    record = {
        "sha256": digest,
        "proposed_label": "dialog",
        "candidate_status": "strong",
        "review_status": "pending_review",
        "reviewed": False,
        "human_label": None,
        "reviewer": None,
        "review_note": "",
        "reviewed_at": None,
        "screen_id": "dialog",
        "known": True,
        "confidence": 0.9,
        "width": width,
        "height": height,
        "matched_groups": ["Enter+旁听"],
        "ocr_texts": ["Enter", "旁听"],
        "ocr_evidence": [
            {"text": "Enter", "score": 0.99, "rect": [10, 10, 40, 20]},
            {"text": "旁听", "score": 0.98, "rect": [60, 10, 40, 20]},
        ],
        "nn": {"known": False},
        "templates": [],
        "sources": {"ocr_semantic": True},
        "perception_wall_ms": 1.0,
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
        "queued_at": "2026-11-27T00:00:00+00:00",
    }
    manifest = {
        "schema_version": 1,
        "mode": "audited_candidate_review",
        "source_report": str(root / "source_report.json"),
        "source_report_sha256": "c" * 64,
        "records": [record],
    }
    path = queue_dir / "review_manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    return path, frame, digest


def make_decision(
    root: Path,
    manifest: Path,
    digest: str,
    *,
    decision="accept",
    label="dialog",
    reviewer_name="fixture-reviewer",
    note="fixture-only integration test",
) -> Path:
    reviewer.review_audited_candidate(
        manifest,
        sha256=digest,
        decision=decision,
        label=label,
        reviewer=reviewer_name,
        note=note,
    )
    queue_hash = hashlib.sha256(manifest.read_bytes()).hexdigest()
    return reviewer.REVIEW_ROOT / f"{queue_hash}.reviews.jsonl"


def run_import(root: Path, decisions: Path, digest: str):
    published = root / "published"
    return importer.import_reviewed_audited_candidate(
        decisions,
        sha256=digest,
        corpus_dir=published / "corpus",
        jsonl_path=published / "labels.jsonl",
        dataset_dir=published / "dataset",
        out_report_path=published / "receipt.json",
    )


def test_accept_imports_corpus_jsonl_and_dataset_without_changing_sources(tmp_path):
    manifest, _, digest = make_queue(tmp_path)
    decisions = make_decision(tmp_path, manifest, digest)
    queue_before = manifest.read_bytes()
    decisions_before = decisions.read_bytes()

    result = run_import(tmp_path, decisions, digest)

    assert result["already_imported"] is False
    assert result["dataset"]["imported"] == 1
    assert result["dataset"]["dataset_check"]["loadable"] is True
    assert result["coverage_counted"] is False
    assert result["input_controller_created"] is False
    capture = result["capture"]
    assert capture["label"] == "dialog"
    assert capture["source_kind"] == "offline_image"
    record = json.loads((tmp_path / "published" / "labels.jsonl").read_text(encoding="utf-8"))
    assert record["teacher"] == "reviewed_audited_candidate"
    assert record["meta"]["reviewer"] == "fixture-reviewer"
    assert record["meta"]["decision_sha256"] == result["decision_sha256"]
    assert importer.IMPORT_LOCK.is_file()
    assert manifest.read_bytes() == queue_before
    assert decisions.read_bytes() == decisions_before


def test_corrected_target_label_with_note_is_imported(tmp_path):
    manifest, _, digest = make_queue(tmp_path)
    decisions = make_decision(
        tmp_path,
        manifest,
        digest,
        label="light_cone_detail",
        note="人工确认为光锥详情",
    )

    result = run_import(tmp_path, decisions, digest)

    assert result["label"] == "light_cone_detail"
    assert result["capture"]["label"] == "light_cone_detail"


def test_arbitrary_label_is_rejected_even_with_valid_decision_hash(tmp_path):
    manifest, _, digest = make_queue(tmp_path)
    decisions = make_decision(tmp_path, manifest, digest)
    record = json.loads(decisions.read_text(encoding="utf-8"))
    record["human_label"] = "world"
    record["decision_sha256"] = reviewer._decision_hash(record)
    decisions.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="白名单"):
        run_import(tmp_path, decisions, digest)

    assert not (tmp_path / "published").exists()


def test_test_only_decision_is_rejected_before_publishing(tmp_path):
    manifest, _, digest = make_queue(tmp_path)
    decisions = make_decision(
        tmp_path,
        manifest,
        digest,
        reviewer_name="test-reviewer",
        note="test-only validation; not user human confirmation",
    )

    with pytest.raises(ValueError, match="test-only"):
        run_import(tmp_path, decisions, digest)

    assert not (tmp_path / "published").exists()


def test_reject_decision_is_not_imported(tmp_path):
    manifest, _, digest = make_queue(tmp_path)
    decisions = make_decision(tmp_path, manifest, digest, decision="reject", label="dialog")

    with pytest.raises(ValueError, match="accept"):
        run_import(tmp_path, decisions, digest)


def test_invalid_decision_hash_is_rejected(tmp_path):
    manifest, _, digest = make_queue(tmp_path)
    decisions = make_decision(tmp_path, manifest, digest)
    record = json.loads(decisions.read_text(encoding="utf-8"))
    record["decision_sha256"] = "0" * 64
    decisions.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="decision_sha256"):
        run_import(tmp_path, decisions, digest)


def test_queue_tamper_is_rejected(tmp_path):
    manifest, _, digest = make_queue(tmp_path)
    decisions = make_decision(tmp_path, manifest, digest)
    manifest.write_bytes(manifest.read_bytes() + b" ")

    with pytest.raises(ValueError, match="来源队列哈希不一致"):
        run_import(tmp_path, decisions, digest)


def test_candidate_snapshot_mismatch_is_rejected(tmp_path):
    manifest, _, digest = make_queue(tmp_path)
    decisions = make_decision(tmp_path, manifest, digest)
    record = json.loads(decisions.read_text(encoding="utf-8"))
    record["candidate"]["proposed_label"] = "light_cone_detail"
    record["decision_sha256"] = reviewer._decision_hash(record)
    decisions.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="候选快照"):
        run_import(tmp_path, decisions, digest)


def test_frame_hash_mismatch_is_rejected(tmp_path):
    manifest, frame, digest = make_queue(tmp_path)
    decisions = make_decision(tmp_path, manifest, digest)
    frame.write_bytes(frame.read_bytes() + b"tampered")

    with pytest.raises(ValueError, match="哈希不一致"):
        run_import(tmp_path, decisions, digest)

    assert not (tmp_path / "published").exists()


def test_frame_replaced_after_hash_read_publishes_only_validated_snapshot(tmp_path, monkeypatch):
    manifest, frame, digest = make_queue(tmp_path)
    decisions = make_decision(tmp_path, manifest, digest)
    validated_bytes = frame.read_bytes()
    replacement = np.full((1080, 1920, 3), 203, dtype=np.uint8)
    ok, replacement_png = cv2.imencode(".png", replacement)
    assert ok
    original_validate = importer._validate_decision

    def validate_then_replace(*args, **kwargs):
        validated = original_validate(*args, **kwargs)
        frame.write_bytes(replacement_png.tobytes())
        return validated

    monkeypatch.setattr(importer, "_validate_decision", validate_then_replace)

    result = run_import(tmp_path, decisions, digest)

    published = tmp_path / "published"
    capture_path = Path(result["capture"]["path"])
    dataset_images = list((published / "dataset" / "images").glob("*"))
    assert frame.read_bytes() == replacement_png.tobytes()
    assert capture_path.read_bytes() == validated_bytes
    assert hashlib.sha256(capture_path.read_bytes()).hexdigest() == digest
    assert result["capture"]["sha256"] == digest
    assert len(dataset_images) == 1
    assert dataset_images[0].read_bytes() == validated_bytes


def test_non_16_9_frame_is_rejected(tmp_path):
    manifest, _, digest = make_queue(tmp_path, image_size=(768, 1365))
    decisions = make_decision(tmp_path, manifest, digest)

    with pytest.raises(ValueError, match="16:9"):
        run_import(tmp_path, decisions, digest)


def test_nonempty_dataset_is_rejected_before_publishing(tmp_path):
    manifest, _, digest = make_queue(tmp_path)
    decisions = make_decision(tmp_path, manifest, digest)
    dataset = tmp_path / "published" / "dataset"
    dataset.mkdir(parents=True)
    (dataset / "keep.txt").write_text("keep", encoding="utf-8")

    with pytest.raises(FileExistsError, match="不存在或为空"):
        run_import(tmp_path, decisions, digest)

    assert not (tmp_path / "published" / "corpus").exists()
    assert (dataset / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_publication_failure_rolls_back_all_outputs(tmp_path, monkeypatch):
    manifest, _, digest = make_queue(tmp_path)
    decisions = make_decision(tmp_path, manifest, digest)

    def fail_import(*args, **kwargs):
        raise OSError("simulated dataset import failure")

    monkeypatch.setattr(importer, "import_labels_jsonl", fail_import)
    with pytest.raises(OSError, match="simulated"):
        run_import(tmp_path, decisions, digest)

    published = tmp_path / "published"
    assert not (published / "corpus").exists()
    assert not (published / "labels.jsonl").exists()
    assert not (published / "dataset").exists()
    assert not (published / "receipt.json").exists()


def test_repeating_import_is_idempotent(tmp_path):
    manifest, _, digest = make_queue(tmp_path)
    decisions = make_decision(tmp_path, manifest, digest)
    run_import(tmp_path, decisions, digest)

    result = run_import(tmp_path, decisions, digest)

    assert result["already_imported"] is True


def test_tampered_receipt_is_rejected(tmp_path):
    manifest, _, digest = make_queue(tmp_path)
    decisions = make_decision(tmp_path, manifest, digest)
    run_import(tmp_path, decisions, digest)
    receipt_path = tmp_path / "published" / "receipt.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    receipt["label"] = "world"
    receipt_path.write_text(json.dumps(receipt, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError, match="回执"):
        run_import(tmp_path, decisions, digest)


def test_nonempty_jsonl_is_rejected_without_overwrite(tmp_path):
    manifest, _, digest = make_queue(tmp_path)
    decisions = make_decision(tmp_path, manifest, digest)
    jsonl = tmp_path / "published" / "labels.jsonl"
    jsonl.parent.mkdir(parents=True)
    jsonl.write_text("keep\n", encoding="utf-8")

    with pytest.raises(FileExistsError, match="非空"):
        run_import(tmp_path, decisions, digest)

    assert jsonl.read_text(encoding="utf-8") == "keep\n"
    assert not (tmp_path / "published" / "corpus").exists()


def test_receipt_detects_capture_tamper(tmp_path):
    manifest, _, digest = make_queue(tmp_path)
    decisions = make_decision(tmp_path, manifest, digest)
    result = run_import(tmp_path, decisions, digest)
    capture_path = Path(result["capture"]["path"])
    capture_path.write_bytes(capture_path.read_bytes() + b"tampered")

    with pytest.raises(ValueError, match="语料帧哈希不一致"):
        run_import(tmp_path, decisions, digest)


def test_symlink_publish_path_is_rejected(tmp_path):
    manifest, _, digest = make_queue(tmp_path)
    decisions = make_decision(tmp_path, manifest, digest)
    published = tmp_path / "published"
    published.mkdir()
    target = tmp_path / "target"
    target.write_text("", encoding="utf-8")
    try:
        (published / "labels.jsonl").symlink_to(target)
    except OSError:
        pytest.skip("current Windows session does not permit symlink creation")

    with pytest.raises(ValueError, match="符号链接"):
        run_import(tmp_path, decisions, digest)


def test_cli_rejects_test_only_without_creating_outputs(tmp_path, capsys):
    manifest, _, digest = make_queue(tmp_path)
    decisions = make_decision(
        tmp_path,
        manifest,
        digest,
        reviewer_name="test-reviewer",
        note="test-only validation; not user human confirmation",
    )
    published = tmp_path / "cli_published"

    code = importer.main([
        "--decisions", str(decisions),
        "--sha256", digest,
        "--corpus-dir", str(published / "corpus"),
        "--jsonl", str(published / "labels.jsonl"),
        "--dataset-dir", str(published / "dataset"),
        "--out-report", str(published / "receipt.json"),
    ])

    assert code == 1
    assert "test-only" in capsys.readouterr().err
    assert not published.exists()
