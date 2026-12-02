"""用户截图训练前置门禁测试。"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from scripts import build_user_screenshot_dataset as builder
from scripts import import_user_screenshots as importer
from scripts import preflight_user_screenshot_training as preflight


@pytest.fixture(autouse=True)
def isolated_locks(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(importer, "IMPORT_LOCK", tmp_path / "import.lock")
    monkeypatch.setattr(builder, "BUILD_LOCK", tmp_path / "build.lock")


def make_batch(root: Path, *, seed: int, batch_name: str, real_preflight_factory=None) -> None:
    checklist = root / "assets/real_capture_checklist.example.json"
    checklist.parent.mkdir(parents=True, exist_ok=True)
    checklist.write_text(json.dumps({
        "schema_version": 1,
        "screens": [{"label": "mail", "note": "邮件"}],
    }), encoding="utf-8")
    image = root / f"mail_{seed}.png"
    canvas = np.full((1080, 1920, 3), 20, dtype=np.uint8)
    offset = seed * 180
    cv2.rectangle(canvas, (80 + offset, 100), (500 + offset, 500), (40, 120, 220), -1)
    cv2.circle(canvas, (1500 - offset, 750), 100 + seed * 5, (220, 80, 40), -1)
    assert cv2.imwrite(str(image), canvas)
    batch = root / "data/user_screenshot_imports/mail" / batch_name
    importer.import_user_screenshots(
        [image],
        label="mail",
        provenance="用户手动提供真实邮件截图",
        checklist_path=checklist,
        preflight_report_path=real_preflight_factory([image], "mail", checklist),
        corpus_dir=batch / "corpus",
        jsonl_path=batch / "labels.jsonl",
        dataset_dir=batch / "dataset",
        out_report_path=batch / "import_report.json",
    )


def make_reports(root: Path, *, evaluation_passed: bool = True, real_preflight_factory=None) -> tuple[Path, Path]:
    make_batch(root, seed=1, batch_name="batch_001", real_preflight_factory=real_preflight_factory)
    make_batch(root, seed=2, batch_name="batch_002", real_preflight_factory=real_preflight_factory)
    build_report = root / "data/reports/user_screenshot_dataset_build.json"
    builder.build_user_screenshot_dataset(
        root / "data/user_screenshot_imports",
        dataset_dir=root / "training_dataset",
        out_report_path=build_report,
    )
    evaluation_report = root / "data/reports/user_screenshot_evaluation.json"
    evaluation_report.write_text(json.dumps({
        "schema_version": 1,
        "mode": "user_screenshot_import_evaluation",
        "import_root": str(root / "data/user_screenshot_imports"),
        "status": "real_imports_evaluated",
        "real_samples": 2,
        "min_known_rate": 0.95,
        "evaluation_passed": evaluation_passed,
        "real_evaluation_passed": evaluation_passed,
        "summary": {"known_match_rate": 1.0, "labels": {"mail": {"samples": 2}}},
        "errors": [],
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "dataset_imported": False,
        "model_trained": False,
        "coverage_counted": False,
        "corpus_created": False,
    }), encoding="utf-8")
    return build_report, evaluation_report


def test_empty_workspace_is_blocked(tmp_path: Path) -> None:
    out = tmp_path / "preflight.json"

    report = preflight.preflight_user_screenshot_training(
        tmp_path,
        dataset_build_report=tmp_path / "missing_build.json",
        evaluation_report=tmp_path / "missing_evaluation.json",
        out_report=out,
    )

    assert report["allowed_to_train"] is False
    assert report["blocking_checks"]
    assert report["model_trained"] is False
    assert preflight.preflight_exit_code(report) == 1


def test_complete_real_pipeline_allows_training(tmp_path: Path, real_preflight_factory) -> None:
    build_report, evaluation_report = make_reports(tmp_path, real_preflight_factory=real_preflight_factory)
    out = tmp_path / "preflight.json"

    report = preflight.preflight_user_screenshot_training(
        tmp_path,
        dataset_build_report=build_report,
        evaluation_report=evaluation_report,
        out_report=out,
    )

    assert report["allowed_to_train"] is True
    assert report["blocking_checks"] == []
    assert report["dataset_path"] == str(tmp_path / "training_dataset")
    assert report["model_trained"] is False
    assert preflight.preflight_exit_code(report) == 0


def test_failed_real_evaluation_blocks_training(tmp_path: Path, real_preflight_factory) -> None:
    build_report, evaluation_report = make_reports(tmp_path, evaluation_passed=False, real_preflight_factory=real_preflight_factory)

    report = preflight.preflight_user_screenshot_training(
        tmp_path,
        dataset_build_report=build_report,
        evaluation_report=evaluation_report,
        out_report=tmp_path / "preflight.json",
    )

    assert report["allowed_to_train"] is False
    assert "real_model_evaluation" in report["blocking_checks"]


def test_missing_dataset_blocks_training(tmp_path: Path, real_preflight_factory) -> None:
    build_report, evaluation_report = make_reports(tmp_path, real_preflight_factory=real_preflight_factory)
    data = json.loads(build_report.read_text(encoding="utf-8"))
    data["dataset_path"] = str(tmp_path / "missing_dataset")
    build_report.write_text(json.dumps(data), encoding="utf-8")

    report = preflight.preflight_user_screenshot_training(
        tmp_path,
        dataset_build_report=build_report,
        evaluation_report=evaluation_report,
        out_report=tmp_path / "preflight.json",
    )

    assert report["allowed_to_train"] is False
    assert "training_dataset" in report["blocking_checks"]


def test_mismatched_import_root_blocks_training(tmp_path: Path, real_preflight_factory) -> None:
    build_report, evaluation_report = make_reports(tmp_path, real_preflight_factory=real_preflight_factory)
    data = json.loads(evaluation_report.read_text(encoding="utf-8"))
    data["import_root"] = str(tmp_path / "other_imports")
    evaluation_report.write_text(json.dumps(data), encoding="utf-8")

    report = preflight.preflight_user_screenshot_training(
        tmp_path,
        dataset_build_report=build_report,
        evaluation_report=evaluation_report,
        out_report=tmp_path / "preflight.json",
    )

    assert report["allowed_to_train"] is False
    assert "report_binding" in report["blocking_checks"]
