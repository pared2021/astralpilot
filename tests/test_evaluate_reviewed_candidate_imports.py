"""已复核候选导入评测测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from scripts import evaluate_reviewed_candidate_imports as evaluator
from scripts import import_reviewed_audited_candidate as importer
from scripts import review_audited_candidate as reviewer


@pytest.fixture(autouse=True)
def use_temp_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(reviewer, "REVIEW_ROOT", tmp_path / "reviews")
    monkeypatch.setattr(importer, "IMPORT_LOCK", tmp_path / "import.lock")


class FakeRunner:
    def __init__(self, assets_root, nn_device, *, known=True, screen_id="dialog", ood_score=0.4) -> None:
        self.assets_root = assets_root
        self.nn_device = nn_device
        self.known = known
        self.screen_id = screen_id
        self.ood_score = ood_score

    def perceive(self, frame):
        return {
            "screen_id": self.screen_id,
            "primary": self.screen_id,
            "known": self.known,
            "confidence": 0.93 if self.known else 0.2,
            "reason": "fixture perception",
            "sources": {"fixture": 1.0},
            "candidates": [[self.screen_id, 0.93]],
            "templates": [],
            "ocr": [],
            "nn": {"known": self.known, "ood_score": self.ood_score, "labels": {}},
            "model": {"fixture": True},
            "elapsed_ms": {"total": 1.0},
            "wall_ms": 1.25,
            "engine": "fixture",
        }


def make_import(
    root: Path,
    *,
    reviewer_name="fixture-reviewer",
    note="fixture-only integration test",
    fixture=True,
    frame_dir: Path | None = None,
    pixel: int | None = None,
):
    queue_dir = root / "queue"
    queue_dir.mkdir(parents=True, exist_ok=True)
    frame = (frame_dir or queue_dir / "frames") / "candidate.png"
    frame.parent.mkdir(parents=True)
    pixel = pixel if pixel is not None else (48 if fixture else 64)
    assert cv2.imwrite(str(frame), np.full((1080, 1920, 3), pixel, dtype=np.uint8))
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
    manifest_path = queue_dir / "review_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    reviewer.review_audited_candidate(
        manifest_path,
        sha256=digest,
        decision="accept",
        label="dialog",
        reviewer=reviewer_name,
        note=note,
    )
    queue_hash = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    decisions = reviewer.REVIEW_ROOT / f"{queue_hash}.reviews.jsonl"
    receipt = root / "imports" / digest / "receipt.json"
    result = importer.import_reviewed_audited_candidate(
        decisions,
        sha256=digest,
        corpus_dir=root / "corpus",
        jsonl_path=root / "imports" / digest / "labels.jsonl",
        dataset_dir=root / "imports" / digest / "dataset",
        out_report_path=receipt,
        fixture=fixture,
    )
    return root, receipt, result


def test_zero_imports_fail_closed(tmp_path):
    out = tmp_path / "evaluation.json"

    report = evaluator.evaluate_reviewed_imports(
        tmp_path / "missing",
        out_path=out,
        runner_factory=FakeRunner,
    )

    assert report["status"] == "no_user_confirmed_imports"
    assert report["receipts_seen"] == 0
    assert report["samples_loaded"] == 0
    assert report["evaluation_passed"] is False
    assert report["real_evaluation_passed"] is False
    assert report["coverage_counted"] is False
    assert json.loads(out.read_text(encoding="utf-8"))["status"] == "no_user_confirmed_imports"


def test_fixture_import_evaluates_without_real_coverage(tmp_path):
    root, _, _ = make_import(tmp_path)
    out = tmp_path / "evaluation.json"

    report = evaluator.evaluate_reviewed_imports(
        root,
        out_path=out,
        allow_fixtures=True,
        runner_factory=FakeRunner,
    )

    assert report["status"] == "fixture_only"
    assert report["evaluation_passed"] is True
    assert report["real_evaluation_passed"] is False
    assert report["real_samples"] == 0
    assert report["fixture_samples"] == 1
    assert report["summary"]["screen_match_rate"] == 1.0
    assert report["summary"]["known_match_rate"] == 1.0
    assert report["ood"]["mean"] == 0.4
    assert report["coverage_counted"] is False
    assert report["dataset_imported"] is False


def test_fixture_is_excluded_by_default(tmp_path):
    root, _, _ = make_import(tmp_path)

    report = evaluator.evaluate_reviewed_imports(
        root,
        out_path=tmp_path / "evaluation.json",
        runner_factory=FakeRunner,
    )

    assert report["status"] == "no_user_confirmed_imports"
    assert report["samples_loaded"] == 0
    assert report["excluded"][0]["reason"] == "fixture_excluded"
    assert report["evaluation_passed"] is False


def test_tampered_capture_fails_closed(tmp_path):
    root, _, result = make_import(tmp_path)
    capture = Path(result["capture"]["path"])
    capture.write_bytes(capture.read_bytes() + b"tampered")

    report = evaluator.evaluate_reviewed_imports(
        root,
        out_path=tmp_path / "evaluation.json",
        allow_fixtures=True,
        runner_factory=FakeRunner,
    )

    assert report["status"] == "invalid_receipts"
    assert report["errors"]
    assert report["evaluation_passed"] is False
    assert report["real_evaluation_passed"] is False


def test_duplicate_receipt_is_deduplicated(tmp_path):
    root, receipt, _ = make_import(tmp_path)

    report = evaluator.evaluate_reviewed_imports(
        root,
        receipts=[str(receipt), str(receipt)],
        out_path=tmp_path / "evaluation.json",
        allow_fixtures=True,
        runner_factory=FakeRunner,
    )

    assert report["samples_loaded"] == 1
    assert any(item["reason"] == "duplicate_sha256" for item in report["excluded"])
    assert report["evaluation_passed"] is True


def test_min_known_rate_gate_uses_measured_fixture_result(tmp_path):
    root, _, _ = make_import(tmp_path)

    report = evaluator.evaluate_reviewed_imports(
        root,
        out_path=tmp_path / "evaluation.json",
        allow_fixtures=True,
        min_known_rate=1.0,
        runner_factory=lambda assets, device: FakeRunner(assets, device, known=False),
    )

    assert report["summary"]["known_match_rate"] == 0.0
    assert report["evaluation_passed"] is False
    assert report["real_evaluation_passed"] is False


def test_decision_kind_separates_test_only_fixture_and_real():
    assert evaluator.decision_kind({"reviewer": "test-reviewer", "review_note": "test-only"}) == "test_only"
    assert evaluator.decision_kind({"reviewer": "fixture-reviewer", "review_note": "fixture"}) == "real"
    assert evaluator.decision_kind({"reviewer": "alice", "review_note": "confirmed"}) == "real"


def test_invalid_min_known_rate_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="0 到 1"):
        evaluator.evaluate_reviewed_imports(
            tmp_path,
            out_path=tmp_path / "evaluation.json",
            min_known_rate=1.1,
        )


def test_cli_zero_imports_returns_one_and_writes_report(tmp_path, capsys):
    out = tmp_path / "evaluation.json"

    code = evaluator.main(["--import-root", str(tmp_path / "missing"), "--out", str(out)])

    output = json.loads(capsys.readouterr().out)
    assert code == 1
    assert output["status"] == "no_user_confirmed_imports"
    assert output["evaluation_passed"] is False
    assert out.is_file()


def test_structured_fixture_marker_is_written(tmp_path):
    _, _, result = make_import(tmp_path)

    assert result["fixture"] is True
    jsonl_record = json.loads((tmp_path / "imports" / result["sha256"] / "labels.jsonl").read_text(encoding="utf-8"))
    assert jsonl_record["meta"]["fixture"] is True


def test_fixture_evaluation_does_not_return_cli_success(tmp_path):
    root, _, _ = make_import(tmp_path)
    report = evaluator.evaluate_reviewed_imports(
        root,
        out_path=tmp_path / "evaluation.json",
        allow_fixtures=True,
        runner_factory=FakeRunner,
    )

    assert report["evaluation_passed"] is True
    assert report["real_evaluation_passed"] is False
    assert evaluator.evaluation_exit_code(report) == 1


def test_missing_structured_fixture_marker_fails_closed(tmp_path):
    root, receipt, _ = make_import(tmp_path)
    data = json.loads(receipt.read_text(encoding="utf-8"))
    data.pop("fixture")
    receipt.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    report = evaluator.evaluate_reviewed_imports(
        root,
        out_path=tmp_path / "evaluation.json",
        allow_fixtures=True,
        runner_factory=FakeRunner,
    )

    assert report["status"] == "invalid_receipts"
    assert report["evaluation_passed"] is False


def test_queue_tamper_fails_closed(tmp_path):
    root, _, result = make_import(tmp_path)
    queue = Path(result["queue_manifest"])
    queue.write_bytes(queue.read_bytes() + b" ")

    report = evaluator.evaluate_reviewed_imports(
        root,
        out_path=tmp_path / "evaluation.json",
        allow_fixtures=True,
        runner_factory=FakeRunner,
    )

    assert report["status"] == "invalid_receipts"
    assert report["errors"]


def test_jsonl_label_tamper_fails_closed_even_with_updated_hashes(tmp_path):
    root, receipt, result = make_import(tmp_path)
    jsonl_path = Path(result["jsonl"])
    record = json.loads(jsonl_path.read_text(encoding="utf-8"))
    record["screen_id"] = "world"
    record["labels"] = ["world"]
    jsonl_path.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")
    new_jsonl_hash = hashlib.sha256(jsonl_path.read_bytes()).hexdigest()
    dataset_report_path = Path(result["dataset_path"]) / "import_report.json"
    dataset_report = json.loads(dataset_report_path.read_text(encoding="utf-8"))
    dataset_report["inputs"][0]["sha256"] = new_jsonl_hash
    dataset_report_path.write_text(json.dumps(dataset_report, ensure_ascii=False), encoding="utf-8")
    receipt_data = json.loads(receipt.read_text(encoding="utf-8"))
    receipt_data["dataset"]["inputs"][0]["sha256"] = new_jsonl_hash
    receipt.write_text(json.dumps(receipt_data, ensure_ascii=False), encoding="utf-8")

    report = evaluator.evaluate_reviewed_imports(
        root,
        out_path=tmp_path / "evaluation.json",
        allow_fixtures=True,
        runner_factory=FakeRunner,
    )

    assert report["status"] == "invalid_receipts"
    assert any("标签" in item["error"] for item in report["errors"])


def test_fixture_conflict_is_detected_before_fixture_filter(tmp_path, monkeypatch):
    samples = [
        {"sha256": "a" * 64, "label": "dialog", "fixture": True},
        {"sha256": "a" * 64, "label": "light_cone_detail", "fixture": False},
    ]
    monkeypatch.setattr(evaluator, "discover_receipts", lambda root, receipts: [tmp_path / "receipt.json"])
    monkeypatch.setattr(
        evaluator,
        "load_import_samples",
        lambda paths, protected_paths: (samples, [], [], []),
    )

    report = evaluator.evaluate_reviewed_imports(
        tmp_path,
        out_path=tmp_path / "evaluation.json",
        allow_fixtures=False,
        runner_factory=FakeRunner,
    )

    assert report["status"] == "invalid_receipts"
    assert report["conflicts"][0]["labels"] == ["dialog", "light_cone_detail"]
    assert report["evaluation_passed"] is False


@pytest.mark.parametrize("target", ["receipt", "jsonl", "queue", "dataset_child"])
def test_evaluation_output_cannot_overwrite_or_enter_inputs(tmp_path, target):
    root, receipt, result = make_import(tmp_path)
    paths = {
        "receipt": receipt,
        "jsonl": Path(result["jsonl"]),
        "queue": Path(result["queue_manifest"]),
        "dataset_child": Path(result["dataset_path"]) / "evaluation.json",
    }
    output = paths[target]
    before = {
        path: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in (receipt, Path(result["jsonl"]), Path(result["queue_manifest"]))
    }

    with pytest.raises(ValueError, match="评测输出路径不能覆盖或写入输入"):
        evaluator.evaluate_reviewed_imports(
            root,
            out_path=output,
            allow_fixtures=True,
            runner_factory=FakeRunner,
        )

    assert all(hashlib.sha256(path.read_bytes()).hexdigest() == digest for path, digest in before.items())
    assert not (Path(result["dataset_path"]) / "evaluation.json").exists()


def test_real_evaluation_requires_explicit_threshold(tmp_path):
    root, _, _ = make_import(
        tmp_path,
        reviewer_name="alice",
        note="user-confirmed import",
        fixture=False,
    )

    report = evaluator.evaluate_reviewed_imports(
        root,
        out_path=tmp_path / "evaluation.json",
        runner_factory=lambda assets, device: FakeRunner(assets, device, known=False),
    )

    assert report["real_samples"] == 1
    assert report["summary"]["known_match_rate"] == 0.0
    assert report["evaluation_passed"] is True
    assert report["real_evaluation_passed"] is False
    assert evaluator.evaluation_exit_code(report) == 1


def test_real_evaluation_explicit_threshold_uses_measured_result(tmp_path):
    root, _, _ = make_import(
        tmp_path,
        reviewer_name="alice",
        note="user-confirmed import",
        fixture=False,
    )

    report = evaluator.evaluate_reviewed_imports(
        root,
        out_path=tmp_path / "evaluation.json",
        min_known_rate=0.0,
        runner_factory=lambda assets, device: FakeRunner(assets, device, known=False),
    )

    assert report["real_samples"] == 1
    assert report["summary"]["known_match_rate"] == 0.0
    assert report["real_evaluation_passed"] is True
    assert evaluator.evaluation_exit_code(report) == 0


def test_invalid_receipt_cannot_overwrite_external_source_frame(tmp_path):
    root, _, result = make_import(tmp_path, frame_dir=tmp_path / "external")
    source = Path(result["source_frame"])
    source.write_bytes(source.read_bytes() + b"tampered")
    before = hashlib.sha256(source.read_bytes()).hexdigest()

    with pytest.raises(ValueError, match="评测输出路径不能覆盖或写入输入"):
        evaluator.evaluate_reviewed_imports(
            root,
            out_path=source,
            allow_fixtures=True,
            runner_factory=FakeRunner,
        )

    assert hashlib.sha256(source.read_bytes()).hexdigest() == before


def test_invalid_receipt_cannot_overwrite_existing_unrelated_report(tmp_path):
    root, _, result = make_import(tmp_path)
    capture = Path(result["capture"]["path"])
    capture.write_bytes(capture.read_bytes() + b"tampered")
    output = tmp_path / "previous_evaluation.json"
    output.write_text("keep-me", encoding="utf-8")

    with pytest.raises(ValueError, match="禁止覆盖已有输出"):
        evaluator.evaluate_reviewed_imports(
            root,
            out_path=output,
            allow_fixtures=True,
            runner_factory=FakeRunner,
        )

    assert output.read_text(encoding="utf-8") == "keep-me"


def test_fixture_frames_cannot_raise_real_evaluation_gate(tmp_path):
    _, fixture_receipt, _ = make_import(tmp_path / "fixture", fixture=True)
    _, real_receipt, _ = make_import(
        tmp_path / "real",
        reviewer_name="alice",
        note="user-confirmed import",
        fixture=False,
    )

    class MixedRunner(FakeRunner):
        def perceive(self, frame):
            known = int(frame.image.mean()) < 60
            return super().perceive(frame) if known else {
                **super().perceive(frame),
                "known": False,
                "confidence": 0.2,
            }

    report = evaluator.evaluate_reviewed_imports(
        tmp_path,
        receipts=[str(fixture_receipt), str(real_receipt)],
        out_path=tmp_path / "evaluation.json",
        allow_fixtures=True,
        min_known_rate=0.5,
        runner_factory=MixedRunner,
    )

    assert report["real_samples"] == 1
    assert report["fixture_samples"] == 1
    assert report["summary"]["known_match_rate"] == 0.5
    assert report["real_summary"]["known_match_rate"] == 0.0
    assert report["real_evaluation_passed"] is False
    assert evaluator.evaluation_exit_code(report) == 1


def test_evaluation_output_cannot_overwrite_assets(tmp_path):
    assets = tmp_path / "assets"
    output = assets / "templates" / "index.json"
    output.parent.mkdir(parents=True)
    output.write_text("keep-me", encoding="utf-8")

    with pytest.raises(ValueError, match="评测输出路径不能写入资产目录"):
        evaluator.evaluate_reviewed_imports(
            tmp_path / "missing",
            out_path=output,
            assets_root=str(assets),
            runner_factory=FakeRunner,
        )

    assert output.read_text(encoding="utf-8") == "keep-me"


def test_evaluation_output_cannot_create_new_asset_file(tmp_path):
    assets = tmp_path / "assets"
    output = assets / "templates" / "new_report.json"

    with pytest.raises(ValueError, match="评测输出路径不能写入资产目录"):
        evaluator.evaluate_reviewed_imports(
            tmp_path / "missing",
            out_path=output,
            assets_root=str(assets),
            runner_factory=FakeRunner,
        )

    assert not output.exists()


def test_real_receipt_wins_same_frame_fixture_duplicate(tmp_path):
    _, fixture_receipt, _ = make_import(tmp_path / "fixture", fixture=True, pixel=48)
    _, real_receipt, _ = make_import(
        tmp_path / "real",
        reviewer_name="alice",
        note="user-confirmed import",
        fixture=False,
        pixel=48,
    )

    report = evaluator.evaluate_reviewed_imports(
        tmp_path,
        receipts=[str(fixture_receipt), str(real_receipt)],
        out_path=tmp_path / "evaluation.json",
        allow_fixtures=True,
        min_known_rate=0.0,
        runner_factory=lambda assets, device: FakeRunner(assets, device, known=False),
    )

    assert report["real_samples"] == 1
    assert report["fixture_samples"] == 0
    assert report["real_evaluation_passed"] is True
    assert any(item["reason"] == "duplicate_sha256" for item in report["excluded"])
