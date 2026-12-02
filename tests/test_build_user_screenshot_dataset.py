"""用户截图批次汇总训练数据集测试。"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from scripts import build_user_screenshot_dataset as builder
from scripts import import_user_screenshots as importer


@pytest.fixture(autouse=True)
def isolated_build_lock(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(builder, "BUILD_LOCK", tmp_path / "build.lock")


def make_batch(
    root: Path,
    monkeypatch,
    *,
    label: str = "mail",
    seed: int = 0,
    batch_name: str = "batch_001",
    fixture: bool = False,
    real_preflight_factory=None,
) -> Path:
    checklist = root / "assets/real_capture_checklist.example.json"
    checklist.parent.mkdir(parents=True, exist_ok=True)
    checklist.write_text(json.dumps({
        "schema_version": 1,
        "screens": [
            {"label": "mail", "note": "邮件"},
            {"label": "sign_in", "note": "签到"},
        ],
    }), encoding="utf-8")
    image = root / f"{label}_{seed}.png"
    canvas = np.full((1080, 1920, 3), 20, dtype=np.uint8)
    offset = seed * 180
    cv2.rectangle(canvas, (80 + offset, 100), (500 + offset, 500), (40, 120, 220), -1)
    cv2.circle(canvas, (1500 - offset, 750), 100 + seed * 5, (220, 80, 40), -1)
    assert cv2.imwrite(str(image), canvas)
    monkeypatch.setattr(importer, "IMPORT_LOCK", root / "import.lock")
    batch = root / "data/user_screenshot_imports" / label / batch_name
    result = importer.import_user_screenshots(
        [image],
        label=label,
        provenance="test-only fixture" if fixture else "用户手动提供真实截图",
        checklist_path=checklist,
        preflight_report_path=None if fixture else real_preflight_factory([image], label, checklist),
        fixture=fixture,
        corpus_dir=batch / "corpus",
        jsonl_path=batch / "labels.jsonl",
        dataset_dir=batch / "dataset",
        out_report_path=batch / "import_report.json",
    )
    return Path(result["jsonl_path"])


def paths(root: Path) -> dict[str, Path]:
    return {
        "dataset_dir": root / "merged_dataset",
        "out_report_path": root / "build_report.json",
    }


def test_zero_batches_fail_closed(tmp_path: Path) -> None:
    output = paths(tmp_path)

    report = builder.build_user_screenshot_dataset(
        tmp_path / "missing",
        **output,
    )

    assert report["status"] == "no_user_screenshot_batches"
    assert report["ready_for_training"] is False
    assert not output["dataset_dir"].exists()
    assert builder.build_exit_code(report) == 1


def test_two_independent_batches_build_loadable_dataset(tmp_path: Path, monkeypatch, real_preflight_factory) -> None:
    make_batch(tmp_path, monkeypatch, seed=1, batch_name="batch_001", real_preflight_factory=real_preflight_factory)
    make_batch(tmp_path, monkeypatch, seed=2, batch_name="batch_002", real_preflight_factory=real_preflight_factory)
    output = paths(tmp_path)

    report = builder.build_user_screenshot_dataset(
        tmp_path / "data/user_screenshot_imports",
        **output,
    )

    assert report["status"] == "ready_for_training"
    assert report["ready_for_training"] is True
    assert report["unique_frames"] == 2
    assert report["per_label"]["mail"]["independent_groups"] == 2
    assert report["dataset"]["dataset_check"]["loadable"] is True
    assert output["dataset_dir"].is_dir()
    assert builder.build_exit_code(report) == 0


def test_duplicate_batches_do_not_pass_independent_gate(tmp_path: Path, monkeypatch, real_preflight_factory) -> None:
    make_batch(tmp_path, monkeypatch, seed=1, batch_name="batch_001", real_preflight_factory=real_preflight_factory)
    make_batch(tmp_path, monkeypatch, seed=1, batch_name="batch_002", real_preflight_factory=real_preflight_factory)
    output = paths(tmp_path)

    report = builder.build_user_screenshot_dataset(
        tmp_path / "data/user_screenshot_imports",
        **output,
    )

    assert report["status"] == "insufficient_independent_groups"
    assert report["unique_frames"] == 1
    assert report["per_label"]["mail"]["independent_groups"] == 1
    assert report["ready_for_training"] is False
    assert not output["dataset_dir"].exists()


def test_cross_label_conflict_is_rejected(tmp_path: Path, monkeypatch, real_preflight_factory) -> None:
    make_batch(tmp_path, monkeypatch, label="mail", seed=1, batch_name="batch_001", real_preflight_factory=real_preflight_factory)
    make_batch(tmp_path, monkeypatch, label="sign_in", seed=1, batch_name="batch_001", real_preflight_factory=real_preflight_factory)
    output = paths(tmp_path)

    report = builder.build_user_screenshot_dataset(
        tmp_path / "data/user_screenshot_imports",
        **output,
    )

    assert report["status"] == "invalid_user_batches"
    assert report["conflicts"]
    assert report["ready_for_training"] is False
    assert not output["dataset_dir"].exists()


def test_fixture_batches_are_excluded(tmp_path: Path, monkeypatch) -> None:
    make_batch(tmp_path, monkeypatch, fixture=True)
    output = paths(tmp_path)

    report = builder.build_user_screenshot_dataset(
        tmp_path / "data/user_screenshot_imports",
        **output,
    )

    assert report["status"] == "no_user_screenshot_batches"
    assert report["excluded"]
    assert report["ready_for_training"] is False
    assert not output["dataset_dir"].exists()


def test_tampered_batch_fails_before_publication(tmp_path: Path, monkeypatch, real_preflight_factory) -> None:
    jsonl = make_batch(tmp_path, monkeypatch, real_preflight_factory=real_preflight_factory)
    record = json.loads(jsonl.read_text(encoding="utf-8"))
    record["labels"] = ["sign_in"]
    jsonl.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")
    output = paths(tmp_path)

    report = builder.build_user_screenshot_dataset(
        tmp_path / "data/user_screenshot_imports",
        **output,
    )

    assert report["status"] == "invalid_user_batches"
    assert report["errors"]
    assert report["ready_for_training"] is False
    assert not output["dataset_dir"].exists()
