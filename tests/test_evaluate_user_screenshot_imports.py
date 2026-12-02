"""用户截图批次真实评测测试。"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from scripts import evaluate_user_screenshot_imports as evaluator
from scripts import import_user_screenshots as importer


class FakeRunner:
    def __init__(self, assets_root, nn_device, *, known=True, screen_id="mail", ood_score=0.4) -> None:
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
            "sources": {"template": 1.0},
            "candidates": [[self.screen_id, 0.93]],
            "templates": [],
            "ocr": [],
            "nn": {"labels": {"mail": 0.93}, "known": self.known, "ood_score": self.ood_score,
                   "model_version": "onnx:uinet"},
            "model": {"ready": True, "backend": "onnx", "num_labels": 1, "labels": ["mail"]},
            "elapsed_ms": {"total": 1.0},
            "wall_ms": 1.25,
            "engine": {"nn_ready": True},
        }


def make_import(root: Path, monkeypatch, *, fixture: bool = False, batch_name: str = "batch_001", real_preflight_factory=None) -> Path:
    checklist = root / "assets/real_capture_checklist.example.json"
    checklist.parent.mkdir(parents=True, exist_ok=True)
    checklist.write_text(json.dumps({
        "schema_version": 1,
        "screens": [{"label": "mail", "note": "邮件"}],
    }), encoding="utf-8")
    image = root / "mail.png"
    assert cv2.imwrite(str(image), np.full((1080, 1920, 3), 40, dtype=np.uint8))
    monkeypatch.setattr(importer, "IMPORT_LOCK", root / "import.lock")
    batch = root / "data/user_screenshot_imports/mail" / batch_name
    result = importer.import_user_screenshots(
        [image],
        label="mail",
        provenance="test-only fixture" if fixture else "用户手动提供邮件截图",
        checklist_path=checklist,
        preflight_report_path=None if fixture else real_preflight_factory([image], "mail", checklist),
        fixture=fixture,
        corpus_dir=batch / "corpus",
        jsonl_path=batch / "labels.jsonl",
        dataset_dir=batch / "dataset",
        out_report_path=batch / "import_report.json",
    )
    return Path(result["jsonl_path"])


def test_zero_user_imports_fail_closed(tmp_path: Path) -> None:
    out = tmp_path / "evaluation.json"

    report = evaluator.evaluate_user_imports(
        tmp_path / "missing",
        out_path=out,
        runner_factory=FakeRunner,
    )

    assert report["status"] == "no_user_screenshot_imports"
    assert report["real_samples"] == 0
    assert report["real_evaluation_passed"] is False
    assert evaluator.evaluation_exit_code(report) == 1
    assert out.is_file()


def test_real_user_import_is_evaluated(tmp_path: Path, monkeypatch, real_preflight_factory) -> None:
    make_import(tmp_path, monkeypatch, real_preflight_factory=real_preflight_factory)
    out = tmp_path / "evaluation.json"

    report = evaluator.evaluate_user_imports(
        tmp_path / "data/user_screenshot_imports",
        out_path=out,
        min_known_rate=1.0,
        runner_factory=FakeRunner,
    )

    assert report["status"] == "real_imports_evaluated"
    assert report["real_samples"] == 1
    assert report["summary"]["known_match_rate"] == 1.0
    assert report["nn_summary"]["supported_known_match_rate"] == 1.0
    assert report["evaluation_passed"] is True
    assert report["nn_evaluation_passed"] is True
    assert report["real_evaluation_passed"] is True
    assert all(report[field] is False for field in (
        "game_window_connected",
        "input_controller_created",
        "keyboard_mouse_input_sent",
        "dataset_imported",
        "model_trained",
        "coverage_counted",
        "corpus_created",
    ))
    assert len(report["batches"]) == 1
    assert report["batches"][0]["report_sha256"] == importer._sha256(
        Path(report["batches"][0]["report"]),
    )
    assert evaluator.evaluation_exit_code(report) == 0


def test_real_and_fixture_batches_are_counted_separately(tmp_path: Path, monkeypatch, real_preflight_factory) -> None:
    make_import(tmp_path, monkeypatch, batch_name="real_batch", real_preflight_factory=real_preflight_factory)
    make_import(tmp_path, monkeypatch, batch_name="fixture_batch", fixture=True)

    report = evaluator.evaluate_user_imports(
        tmp_path / "data/user_screenshot_imports",
        out_path=tmp_path / "evaluation.json",
        min_known_rate=1.0,
        runner_factory=FakeRunner,
    )

    assert report["batches_seen"] == 2
    assert len(report["batches"]) == 1
    assert report["real_samples"] == 1
    assert any(item.get("reason") == "fixture" for item in report["excluded"])
    assert report["real_evaluation_passed"] is True


def test_fusion_pass_cannot_hide_nn_threshold_failure(tmp_path: Path, monkeypatch, real_preflight_factory) -> None:
    make_import(tmp_path, monkeypatch, real_preflight_factory=real_preflight_factory)

    class WrongNnRunner(FakeRunner):
        def perceive(self, frame):
            result = super().perceive(frame)
            result["nn"]["labels"] = {"dialog": 0.9, "mail": 0.1}
            result["model"] = {"ready": True, "backend": "onnx", "num_labels": 2,
                               "labels": ["mail", "dialog"]}
            return result

    report = evaluator.evaluate_user_imports(
        tmp_path / "data/user_screenshot_imports",
        out_path=tmp_path / "evaluation.json",
        min_known_rate=1.0,
        runner_factory=WrongNnRunner,
    )

    assert report["summary"]["known_match_rate"] == 1.0
    assert report["nn_summary"]["supported_known_match_rate"] == 0.0
    assert report["evaluation_passed"] is False
    assert report["nn_evaluation_passed"] is False
    assert report["real_evaluation_passed"] is False
    assert evaluator.evaluation_exit_code(report) == 1


@pytest.mark.parametrize("case", ["missing_nn", "invalid_nn", "unsupported_nn"])
def test_real_frames_with_unusable_nn_fail_closed(
    tmp_path: Path,
    monkeypatch,
    real_preflight_factory,
    case: str,
) -> None:
    make_import(tmp_path, monkeypatch, real_preflight_factory=real_preflight_factory)

    class UnusableNnRunner(FakeRunner):
        def perceive(self, frame):
            result = super().perceive(frame)
            if case == "missing_nn":
                result["nn"] = None
            elif case == "invalid_nn":
                result["nn"]["labels"] = {}
            else:
                result["nn"]["labels"] = {"dialog": 0.9}
                result["model"]["labels"] = ["dialog"]
                result["model"]["num_labels"] = 1
            return result

    report = evaluator.evaluate_user_imports(
        tmp_path / "data/user_screenshot_imports",
        out_path=tmp_path / "evaluation.json",
        min_known_rate=1.0,
        runner_factory=UnusableNnRunner,
    )

    assert report["status"] == "real_imports_evaluated"
    assert report["real_samples"] == 1
    assert report["summary"]["known_match_rate"] == 1.0
    assert report["evaluation_passed"] is False
    assert report["nn_evaluation_passed"] is False
    assert report["real_evaluation_passed"] is False
    if case == "unsupported_nn":
        assert report["nn_summary"]["supported_samples"] == 0
        assert report["nn_summary"]["invalid_prediction_samples"] == 0
    else:
        assert report["nn_summary"]["invalid_prediction_samples"] == 1
    assert evaluator.evaluation_exit_code(report) == 1


def test_fixture_user_import_is_excluded(tmp_path: Path, monkeypatch) -> None:
    make_import(tmp_path, monkeypatch, fixture=True)

    report = evaluator.evaluate_user_imports(
        tmp_path / "data/user_screenshot_imports",
        out_path=tmp_path / "evaluation.json",
        min_known_rate=1.0,
        runner_factory=FakeRunner,
    )

    assert report["status"] == "no_user_screenshot_imports"
    assert report["real_samples"] == 0
    assert report["excluded"]
    assert report["real_evaluation_passed"] is False


def test_tampered_user_import_fails_closed(tmp_path: Path, monkeypatch, real_preflight_factory) -> None:
    jsonl = make_import(tmp_path, monkeypatch, real_preflight_factory=real_preflight_factory)
    record = json.loads(jsonl.read_text(encoding="utf-8"))
    record["labels"] = ["sign_in"]
    jsonl.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")

    report = evaluator.evaluate_user_imports(
        tmp_path / "data/user_screenshot_imports",
        out_path=tmp_path / "evaluation.json",
        runner_factory=FakeRunner,
    )

    assert report["status"] == "invalid_user_imports"
    assert report["errors"]
    assert report["real_samples"] == 0
    assert report["real_evaluation_passed"] is False


def test_threshold_failure_returns_one(tmp_path: Path, monkeypatch, capsys, real_preflight_factory) -> None:
    make_import(tmp_path, monkeypatch, real_preflight_factory=real_preflight_factory)
    out = tmp_path / "evaluation.json"

    code = evaluator.main([
        "--import-root", str(tmp_path / "data/user_screenshot_imports"),
        "--out", str(out),
        "--min-known-rate", "1.0",
    ])

    output = json.loads(capsys.readouterr().out)
    assert code == 1
    assert output["status"] == "real_imports_evaluated"
    assert output["real_evaluation_passed"] is False
