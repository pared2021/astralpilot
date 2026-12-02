"""历史审计候选人工复核队列测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from scripts import queue_audited_candidates as queuer


def make_report(
    root: Path,
    *,
    label: str = "dialog",
    status: str = "strong",
    image_size: tuple[int, int] = (1080, 1920),
    value: int = 64,
) -> tuple[Path, Path, str]:
    height, width = image_size
    frame = root / "source.png"
    assert cv2.imwrite(str(frame), np.full((height, width, 3), value, dtype=np.uint8))
    digest = hashlib.sha256(frame.read_bytes()).hexdigest()
    matched = {
        "dialog": ["Enter+旁听"],
        "light_cone_detail": ["光锥详情+叠影"],
        "daily_reward": ["实训奖励+确认"],
        "mail": ["邮件+一键领取"],
        "sign_in": ["每日签到"],
    }
    matched_groups = matched[label]
    selected = ["dialog", "light_cone_detail"] if label in ("dialog", "light_cone_detail") else [label]
    semantic_groups = {
        "dialog": ["Enter+旁听", "自动+加速"],
        "light_cone_detail": ["光锥详情+叠影", "光锥详情+消耗材料", "详情+叠影+自动置入"],
        "daily_reward": ["实训奖励+确认", "获得+确认"],
        "mail": ["邮件+一键领取", "邮件+全部领取", "邮件+已领取", "邮件+帕姆", "邮件+系统"],
        "sign_in": ["每日签到", "签到+已签到"],
    }
    ocr_texts = [term for group in matched_groups for term in group.split("+")]
    result = {
        "status": status,
        "semantic_match": status == "strong",
        "matched_groups": matched_groups,
        "ocr_texts": ocr_texts,
        "ocr_evidence": [
            {"text": term, "score": 0.99, "rect": [0, 0, 10, 10]}
            for term in ocr_texts
        ],
        "screen_id": label,
        "known": status == "strong",
        "confidence": 0.9,
    }
    report = {
        "schema_version": 1,
        "mode": "read_only_dialog_lightcone_frame_audit",
        "labels": selected,
        "min_confidence": 0.45,
        "min_ocr_score": 0.8,
        "semantic_groups": {
            name: semantic_groups[name] for name in selected
        },
        "frames": [{
            "sha256": digest,
            "width": width,
            "height": height,
            "screen_id": label,
            "known": status == "strong",
            "confidence": 0.9,
            "nn": {"known": status == "strong"},
            "templates": [],
            "sources": {},
            "perception_wall_ms": 1.0,
            "labels": {
                name: result if name == label else {"status": "rejected"}
                for name in selected
            },
        }],
        "candidates": {
            name: [{
                "path": str(frame.resolve()),
                "sha256": digest,
                "status": status,
                "confidence": 0.9,
                "matched_groups": matched_groups,
                "screen_id": label,
                "known": status == "strong",
            }] if name == label else []
            for name in selected
        },
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "coverage_counted": False,
        "dataset_imported": False,
    }
    path = root / "audit_report.json"
    path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    return frame, path, digest


def run_queue(root: Path, report: Path, *, labels=("dialog",)):
    return queuer.queue_audited_candidates(report, root / "review", labels=labels)


def test_strong_candidate_is_copied_to_pending_review_without_publishing(tmp_path):
    _, report, digest = make_report(tmp_path)

    result = run_queue(tmp_path, report)

    manifest = json.loads((tmp_path / "review" / "review_manifest.json").read_text(encoding="utf-8"))
    record = manifest["records"][0]
    assert result["queued"] == 1
    assert result["pending_review"] == 1
    assert record["sha256"] == digest
    assert record["proposed_label"] == "dialog"
    assert record["review_status"] == "pending_review"
    assert record["reviewed"] is False
    assert record["human_label"] is None
    assert record["ocr_evidence"]
    assert Path(record["frame_path"]).is_file()
    assert hashlib.sha256(Path(record["frame_path"]).read_bytes()).hexdigest() == digest
    assert (tmp_path / "review" / ".review_manifest.lock").is_file()
    assert not (tmp_path / "review" / "corpus").exists()
    assert not (tmp_path / "review" / "dataset").exists()
    assert result["coverage_counted"] is False
    assert result["dataset_imported"] is False


def test_daily_reward_candidate_can_be_queued(tmp_path):
    _, report, digest = make_report(tmp_path, label="daily_reward")

    result = run_queue(tmp_path, report, labels=("daily_reward",))

    manifest = json.loads((tmp_path / "review" / "review_manifest.json").read_text(encoding="utf-8"))
    record = manifest["records"][0]
    assert result["queued"] == 1
    assert record["sha256"] == digest
    assert record["proposed_label"] == "daily_reward"
    assert record["matched_groups"] == ["实训奖励+确认"]
    assert record["review_status"] == "pending_review"
    assert record["dataset_imported"] is False


def test_mock_offline_report_is_rejected_from_review_queue(tmp_path):
    _, report, _ = make_report(tmp_path, label="daily_reward")
    data = json.loads(report.read_text(encoding="utf-8"))
    data["source_kind"] = "mock_offline_validation"
    report.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError, match="mock"):
        run_queue(tmp_path, report, labels=("daily_reward",))

    assert not (tmp_path / "review" / "review_manifest.json").exists()


def test_non_strong_candidate_is_rejected_before_writing_manifest(tmp_path):
    _, report, _ = make_report(tmp_path, status="semantic_only")

    with pytest.raises(ValueError, match="strong"):
        run_queue(tmp_path, report)

    assert not (tmp_path / "review" / "review_manifest.json").exists()


def test_candidate_hash_mismatch_is_rejected(tmp_path):
    frame, report, _ = make_report(tmp_path)
    frame.write_bytes(frame.read_bytes() + b"tampered")

    with pytest.raises(ValueError, match="SHA-256"):
        run_queue(tmp_path, report)

    assert not (tmp_path / "review" / "review_manifest.json").exists()


def test_report_input_behavior_is_rejected(tmp_path):
    _, report, _ = make_report(tmp_path)
    data = json.loads(report.read_text(encoding="utf-8"))
    data["keyboard_mouse_input_sent"] = True
    report.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError, match="keyboard_mouse_input_sent"):
        run_queue(tmp_path, report)


def test_non_16_9_candidate_is_rejected(tmp_path):
    _, report, _ = make_report(tmp_path, image_size=(768, 1365))

    with pytest.raises(ValueError, match="16:9"):
        run_queue(tmp_path, report)


def test_repeat_queue_is_idempotent(tmp_path):
    _, report, digest = make_report(tmp_path)

    first = run_queue(tmp_path, report)
    manifest_path = tmp_path / "review" / "review_manifest.json"
    before = manifest_path.read_bytes()
    second = run_queue(tmp_path, report)

    assert first["queued"] == 1
    assert second["queued"] == 0
    assert second["duplicates"] == 1
    assert manifest_path.read_bytes() == before
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert len(manifest["records"]) == 1
    assert manifest["records"][0]["sha256"] == digest


def test_same_candidate_with_cross_label_conflict_is_rejected(tmp_path):
    _, report, digest = make_report(tmp_path)
    data = json.loads(report.read_text(encoding="utf-8"))
    candidate = dict(data["candidates"]["dialog"][0])
    candidate["screen_id"] = "light_cone_detail"
    candidate["matched_groups"] = ["光锥详情+叠影"]
    data["candidates"]["light_cone_detail"] = [candidate]
    data["frames"][0]["labels"]["light_cone_detail"] = dict(data["frames"][0]["labels"]["dialog"])
    data["frames"][0]["labels"]["light_cone_detail"]["screen_id"] = "light_cone_detail"
    report.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError, match="跨标签冲突"):
        run_queue(tmp_path, report, labels=("dialog", "light_cone_detail"))

    assert not (tmp_path / "review" / "review_manifest.json").exists()


def test_missing_ocr_evidence_is_rejected(tmp_path):
    _, report, _ = make_report(tmp_path)
    data = json.loads(report.read_text(encoding="utf-8"))
    data["frames"][0]["labels"]["dialog"]["ocr_evidence"] = []
    report.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError, match="OCR 证据"):
        run_queue(tmp_path, report)


def test_nan_confidence_is_rejected(tmp_path):
    _, report, _ = make_report(tmp_path)
    data = json.loads(report.read_text(encoding="utf-8"))
    data["candidates"]["dialog"][0]["confidence"] = float("nan")
    report.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError, match="有限数值"):
        run_queue(tmp_path, report)


def test_near_16_9_candidate_is_rejected(tmp_path):
    _, report, _ = make_report(tmp_path, image_size=(1080, 1921))

    with pytest.raises(ValueError, match="16:9"):
        run_queue(tmp_path, report)


def test_existing_destination_is_not_overwritten(tmp_path):
    _, report, digest = make_report(tmp_path)
    destination = tmp_path / "review" / "frames" / f"{digest}.png"
    destination.parent.mkdir(parents=True)
    destination.write_bytes(b"keep")

    with pytest.raises(FileExistsError, match="拒绝覆盖"):
        run_queue(tmp_path, report)

    assert destination.read_bytes() == b"keep"
    assert not (tmp_path / "review" / "review_manifest.json").exists()


def test_manifest_write_failure_removes_new_copies(tmp_path, monkeypatch):
    _, report, _ = make_report(tmp_path)

    def fail_write(*args, **kwargs):
        raise OSError("simulated manifest write failure")

    monkeypatch.setattr(queuer, "write_report", fail_write)
    with pytest.raises(OSError, match="simulated"):
        run_queue(tmp_path, report)

    assert not (tmp_path / "review" / "review_manifest.json").exists()
    assert not any((tmp_path / "review" / "frames").glob("*.png"))


def test_existing_manifest_safety_tamper_is_rejected(tmp_path):
    _, report, _ = make_report(tmp_path)
    run_queue(tmp_path, report)
    manifest_path = tmp_path / "review" / "review_manifest.json"
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    data["records"][0]["input_controller_created"] = True
    manifest_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError, match="安全字段"):
        run_queue(tmp_path, report)


def test_top_level_fusion_mismatch_is_rejected(tmp_path):
    _, report, _ = make_report(tmp_path)
    data = json.loads(report.read_text(encoding="utf-8"))
    data["frames"][0]["screen_id"] = "main_menu"
    data["frames"][0]["known"] = False
    data["frames"][0]["confidence"] = 0.0
    report.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError, match="顶层融合证据"):
        run_queue(tmp_path, report)


def test_custom_semantic_group_whitelist_is_rejected(tmp_path):
    _, report, _ = make_report(tmp_path)
    data = json.loads(report.read_text(encoding="utf-8"))
    data["semantic_groups"]["dialog"] = ["+"]
    report.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError, match="白名单"):
        run_queue(tmp_path, report)


def test_ocr_rectangle_outside_frame_is_rejected(tmp_path):
    _, report, _ = make_report(tmp_path)
    data = json.loads(report.read_text(encoding="utf-8"))
    data["frames"][0]["labels"]["dialog"]["ocr_evidence"][0]["rect"] = [0, 0, 1921, 10]
    report.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError, match="超出画面范围"):
        run_queue(tmp_path, report)


def test_copy_revalidates_source_hash(tmp_path, monkeypatch):
    _, report, _ = make_report(tmp_path)
    original_copy = queuer.shutil.copyfile

    def tamper_copy(source, destination):
        original_copy(source, destination)
        path = Path(destination)
        path.write_bytes(path.read_bytes() + b"tampered")

    monkeypatch.setattr(queuer.shutil, "copyfile", tamper_copy)
    with pytest.raises(ValueError, match="副本 SHA-256"):
        run_queue(tmp_path, report)

    assert not (tmp_path / "review" / "review_manifest.json").exists()
    assert not any((tmp_path / "review" / "frames").glob("*.png"))


def test_published_manifest_is_immutable_for_new_candidates(tmp_path):
    _, first_report, _ = make_report(tmp_path)
    run_queue(tmp_path, first_report)
    manifest_path = tmp_path / "review" / "review_manifest.json"
    before = manifest_path.read_bytes()
    second_root = tmp_path / "second"
    second_root.mkdir()
    _, second_report, _ = make_report(second_root, value=80)

    with pytest.raises(ValueError, match="不可变"):
        queuer.queue_audited_candidates(second_report, tmp_path / "review")

    assert manifest_path.read_bytes() == before
    assert len(list((tmp_path / "review" / "frames").glob("*.png"))) == 1


def test_cli_prints_safety_contract(tmp_path, capsys):
    _, report, _ = make_report(tmp_path)

    code = queuer.main([
        "--report", str(report),
        "--out-dir", str(tmp_path / "cli_review"),
        "--label", "dialog",
    ])

    output = json.loads(capsys.readouterr().out)
    assert code == 0
    assert output["pending_review"] == 1
    assert output["input_controller_created"] is False
    assert output["keyboard_mouse_input_sent"] is False
    assert output["coverage_counted"] is False
    assert output["dataset_imported"] is False
