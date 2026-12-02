"""审计候选独立人工复核落盘测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from scripts import review_audited_candidate as reviewer

SHA = "66bdf74cd1fc584e7f7e04021227e1c798e656c13657c74d351825f91c60401c"
SOURCE_REPORT_SHA = "c" * 64


@pytest.fixture(autouse=True)
def use_temp_review_root(tmp_path, monkeypatch):
    monkeypatch.setattr(reviewer, "REVIEW_ROOT", tmp_path / "reviews")


def make_queue(root: Path) -> tuple[Path, Path]:
    queue_dir = root / "queue"
    frame = queue_dir / "frames" / f"{SHA}.png"
    frame.parent.mkdir(parents=True)
    assert cv2.imwrite(str(frame), np.full((1080, 1920, 3), 48, dtype=np.uint8))
    record = {
        "sha256": SHA,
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
        "width": 1920,
        "height": 1080,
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
        "source_report_sha256": SOURCE_REPORT_SHA,
        "source_path": str(frame),
        "frame_path": str(frame),
        "queued_at": "2026-11-27T00:00:00+00:00",
    }
    manifest = {
        "schema_version": 1,
        "mode": "audited_candidate_review",
        "source_report": str(root / "source_report.json"),
        "source_report_sha256": SOURCE_REPORT_SHA,
        "records": [record],
    }
    path = queue_dir / "review_manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    queue_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    return path, reviewer.REVIEW_ROOT / f"{queue_sha256}.reviews.jsonl"


def run_review(root: Path, manifest: Path, out: Path, **overrides):
    args = {
        "sha256": SHA,
        "decision": "accept",
        "label": "dialog",
        "reviewer": "tester",
        "note": "测试复核",
    }
    args.update(overrides)
    return reviewer.review_audited_candidate(manifest, **args)


def test_accept_writes_independent_decision_without_changing_queue(tmp_path):
    manifest, out = make_queue(tmp_path)
    before = manifest.read_bytes()

    result = run_review(tmp_path, manifest, out)

    assert result["decision"] == "accept"
    assert result["already_recorded"] is False
    assert result["queue_manifest_unchanged"] is True
    assert manifest.read_bytes() == before
    record = json.loads(out.read_text(encoding="utf-8"))
    assert record["kind"] == "human_review_decision"
    assert record["human_label"] == "dialog"
    assert record["reviewer"] == "tester"
    assert record["candidate"]["proposed_label"] == "dialog"
    assert record["candidate"]["ocr_evidence"]
    assert record["queue_manifest_sha256"] == hashlib.sha256(before).hexdigest()
    assert record["coverage_counted"] is False
    assert record["dataset_imported"] is False
    assert not (tmp_path / "corpus").exists()
    assert not (tmp_path / "dataset").exists()


def test_reject_decision_is_persisted(tmp_path):
    manifest, out = make_queue(tmp_path)

    result = run_review(tmp_path, manifest, out, decision="reject", label="dialog")

    record = json.loads(out.read_text(encoding="utf-8"))
    assert result["review_status"] == "rejected"
    assert record["decision"] == "reject"
    assert record["human_label"] == "dialog"


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"sha256": "bad"}, "sha256"),
        ({"decision": "maybe"}, "decision"),
        ({"label": "bad label"}, "label"),
        ({"reviewer": " "}, "reviewer"),
    ],
)
def test_invalid_review_arguments_are_rejected_without_write(tmp_path, overrides, message):
    manifest, out = make_queue(tmp_path)
    before = manifest.read_bytes()

    with pytest.raises(ValueError, match=message):
        run_review(tmp_path, manifest, out, **overrides)

    assert manifest.read_bytes() == before
    assert not out.exists()


def test_arbitrary_label_is_rejected(tmp_path):
    manifest, out = make_queue(tmp_path)

    with pytest.raises(ValueError, match="白名单"):
        run_review(tmp_path, manifest, out, label="world")

    assert not out.exists()


def test_label_correction_requires_note(tmp_path):
    manifest, out = make_queue(tmp_path)

    with pytest.raises(ValueError, match="必须填写备注"):
        run_review(tmp_path, manifest, out, label="light_cone_detail", note="")

    result = run_review(
        tmp_path,
        manifest,
        out,
        label="light_cone_detail",
        note="人工确认为光锥详情",
    )
    assert result["human_label"] == "light_cone_detail"


def test_symlink_review_root_is_rejected(tmp_path):
    manifest, _ = make_queue(tmp_path)
    target = tmp_path / "queue"
    link = tmp_path / "linked_reviews"
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("current Windows session does not permit symlink creation")
    reviewer.REVIEW_ROOT = link

    with pytest.raises(ValueError, match="符号链接"):
        run_review(tmp_path, manifest, tmp_path / "unused.jsonl")


def test_unknown_candidate_is_rejected(tmp_path):
    manifest, out = make_queue(tmp_path)

    with pytest.raises(ValueError, match="不存在"):
        run_review(tmp_path, manifest, out, sha256="b" * 64)

    assert not out.exists()


def test_non_pending_candidate_is_rejected(tmp_path):
    manifest, out = make_queue(tmp_path)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["records"][0].update({
        "review_status": "reviewed",
        "reviewed": True,
        "human_label": "dialog",
        "reviewer": "tester",
    })
    manifest.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError, match="pending_review"):
        run_review(tmp_path, manifest, out)


def test_frame_hash_mismatch_is_rejected(tmp_path):
    manifest, out = make_queue(tmp_path)
    frame = Path(json.loads(manifest.read_text(encoding="utf-8"))["records"][0]["frame_path"])
    frame.write_bytes(frame.read_bytes() + b"tampered")

    with pytest.raises(ValueError, match="哈希不一致"):
        run_review(tmp_path, manifest, out)


def test_decision_path_is_fixed_by_queue_hash(tmp_path):
    manifest, out = make_queue(tmp_path)

    result = run_review(tmp_path, manifest, out)

    assert Path(result["decision_path"]) == out
    assert out.name == f"{hashlib.sha256(manifest.read_bytes()).hexdigest()}.reviews.jsonl"


def test_repeating_same_decision_is_idempotent(tmp_path):
    manifest, out = make_queue(tmp_path)
    run_review(tmp_path, manifest, out)
    before = out.read_bytes()

    result = run_review(tmp_path, manifest, out)

    assert result["already_recorded"] is True
    assert result["review_status"] == "reviewed"
    assert out.read_bytes() == before


def test_conflicting_decision_is_rejected_without_overwrite(tmp_path):
    manifest, out = make_queue(tmp_path)
    run_review(tmp_path, manifest, out)
    before = out.read_bytes()

    with pytest.raises(ValueError, match="不同复核决定"):
        run_review(tmp_path, manifest, out, decision="reject", label="dialog")

    assert out.read_bytes() == before


def test_malformed_existing_jsonl_is_rejected(tmp_path):
    manifest, out = make_queue(tmp_path)
    out.parent.mkdir(parents=True)
    out.write_text("{not-json}\n", encoding="utf-8")

    with pytest.raises(ValueError, match="解析失败"):
        run_review(tmp_path, manifest, out)


def test_existing_decision_from_other_queue_is_rejected(tmp_path):
    manifest, out = make_queue(tmp_path)
    run_review(tmp_path, manifest, out)
    data = json.loads(out.read_text(encoding="utf-8"))
    data["queue_manifest_sha256"] = "d" * 64
    out.write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="来源队列哈希不一致"):
        run_review(tmp_path, manifest, out)


def test_atomic_append_failure_leaves_no_decision(tmp_path, monkeypatch):
    manifest, out = make_queue(tmp_path)
    before = manifest.read_bytes()

    def fail_append(*args, **kwargs):
        raise OSError("simulated append failure")

    monkeypatch.setattr(reviewer, "_atomic_append", fail_append)
    with pytest.raises(OSError, match="simulated"):
        run_review(tmp_path, manifest, out)

    assert not out.exists()
    assert manifest.read_bytes() == before


def test_decision_hash_tamper_is_rejected(tmp_path):
    manifest, out = make_queue(tmp_path)
    run_review(tmp_path, manifest, out)
    data = json.loads(out.read_text(encoding="utf-8"))
    data["decision_sha256"] = "0" * 64
    out.write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="decision_sha256"):
        run_review(tmp_path, manifest, out)


def test_symlink_decision_file_is_rejected(tmp_path):
    manifest, out = make_queue(tmp_path)
    out.parent.mkdir(parents=True)
    target = tmp_path / "target.jsonl"
    target.write_text("", encoding="utf-8")
    try:
        out.symlink_to(target)
    except OSError:
        pytest.skip("current Windows session does not permit symlink creation")

    with pytest.raises(ValueError, match="常规文件"):
        run_review(tmp_path, manifest, out)


def test_manifest_parse_snapshot_mismatch_is_rejected(tmp_path, monkeypatch):
    manifest, out = make_queue(tmp_path)
    original_load = reviewer._load_manifest

    def mismatched_load(path):
        data = original_load(path)
        data["records"][0]["proposed_label"] = "light_cone_detail"
        return data

    monkeypatch.setattr(reviewer, "_load_manifest", mismatched_load)
    with pytest.raises(RuntimeError, match="解析结果与哈希快照不一致"):
        run_review(tmp_path, manifest, out)

    assert not out.exists()


def test_queue_change_before_append_is_rejected(tmp_path, monkeypatch):
    manifest, out = make_queue(tmp_path)
    original_canonical = reviewer._canonical_line
    changed = False

    def mutate_queue(record):
        nonlocal changed
        if not changed:
            manifest.write_bytes(manifest.read_bytes() + b" ")
            changed = True
        return original_canonical(record)

    monkeypatch.setattr(reviewer, "_canonical_line", mutate_queue)
    with pytest.raises(RuntimeError, match="复核期间被修改"):
        run_review(tmp_path, manifest, out)

    assert not out.exists()


def test_cli_prints_safety_contract(tmp_path, capsys):
    manifest, out = make_queue(tmp_path)

    code = reviewer.main([
        "--manifest", str(manifest),
        "--sha256", SHA,
        "--decision", "accept",
        "--label", "dialog",
        "--reviewer", "tester",
    ])

    output = json.loads(capsys.readouterr().out)
    assert code == 0
    assert output["queue_manifest_unchanged"] is True
    assert output["coverage_counted"] is False
    assert output["dataset_imported"] is False
    assert output["input_controller_created"] is False
    assert output["keyboard_mouse_input_sent"] is False
