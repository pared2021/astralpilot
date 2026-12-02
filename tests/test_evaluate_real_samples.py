"""真实语料离线评测器测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from scripts import evaluate_real_samples as evaluator


def write_image(path: Path, value: int = 20, size: tuple[int, int] = (960, 540)) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    width, height = size
    assert cv2.imwrite(str(path), np.full((height, width, 3), value, dtype=np.uint8))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_manifest(path: Path, frames: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema_version": 1, "frames": frames}, ensure_ascii=False), encoding="utf-8")


def sample(path: Path, label: str, digest: str, **extra) -> dict:
    return {
        "path": str(path),
        "label": label,
        "source_kind": "window_capture",
        "sha256": digest,
        "width": 960,
        "height": 540,
        **extra,
    }


def test_load_samples_dedupes_and_excludes_invalid_records(tmp_path):
    image = tmp_path / "world.png"
    digest = write_image(image)
    other = tmp_path / "other.png"
    write_image(other, value=30)
    manifest = tmp_path / "manifest.json"
    write_manifest(manifest, [
        sample(image, "world", digest),
        sample(image, "world", digest),
        sample(image, "map", digest, fixture=True),
        sample(other, "world", "0" * 64),
    ])

    samples, excluded, conflicts = evaluator.load_samples([manifest])

    assert len(samples) == 1
    assert samples[0]["label"] == "world"
    assert samples[0]["sha256"] == digest
    assert {item["reason"] for item in excluded} == {
        "duplicate_sha256", "not_real_source", "sha256_mismatch",
    }
    assert conflicts == []


def test_load_samples_rejects_cross_label_conflict(tmp_path):
    image = tmp_path / "shared.png"
    digest = write_image(image)
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    write_manifest(first, [sample(image, "world", digest)])
    write_manifest(second, [sample(image, "map", digest)])

    samples, excluded, conflicts = evaluator.load_samples([first, second])

    assert samples == []
    assert len(excluded) == 2
    assert all(item["reason"] == "cross_label_conflict" for item in excluded)
    assert conflicts[0]["labels"] == ["map", "world"]


def test_evaluate_and_summarize_known_match(tmp_path):
    world = tmp_path / "world.png"
    map_path = tmp_path / "map.png"
    world_hash = write_image(world)
    map_hash = write_image(map_path, value=40)
    samples = [
        {"label": "world", "path": str(world), "sha256": world_hash,
         "source_kind": "window_capture", "width": 960, "height": 540},
        {"label": "map", "path": str(map_path), "sha256": map_hash,
         "source_kind": "window_capture", "width": 960, "height": 540},
    ]

    class FakeRunner:
        def __init__(self, assets_root, nn_device):
            self.assets_root = assets_root
            self.nn_device = nn_device

        def perceive(self, frame):
            if "world.png" in frame.source:
                return {"screen_id": "world", "primary": "world", "known": True,
                        "confidence": 0.9, "wall_ms": 12.5}
            return {"screen_id": "dialog", "primary": "dialog", "known": True,
                    "confidence": 0.7, "wall_ms": 8.0}

    frames = evaluator.evaluate_samples(samples, runner_factory=FakeRunner)
    summary = evaluator.summarize(frames)

    assert summary["samples"] == 2
    assert summary["screen_match"] == 1
    assert summary["known_match"] == 1
    assert summary["known_match_rate"] == 0.5
    assert summary["labels"]["world"]["known_match_rate"] == 1.0
    assert summary["labels"]["map"]["known_match_rate"] == 0.0
    assert summary["labels"]["map"]["predictions"] == {"dialog": 1}


def test_evaluate_records_invalid_frame_without_running_runner(tmp_path):
    image = tmp_path / "invalid.png"
    digest = write_image(image, size=(1000, 600))
    samples = [{"label": "world", "path": str(image), "sha256": digest,
                "source_kind": "window_capture", "width": 1000, "height": 600}]

    class FakeRunner:
        def __init__(self, assets_root, nn_device):
            raise AssertionError("runner should not be constructed")

    frames = evaluator.evaluate_samples(samples, runner_factory=FakeRunner)

    assert frames[0]["error_type"] == "ValueError"
    assert "16:9" in frames[0]["error"]
    assert evaluator.summarize(frames)["samples"] == 0


def test_summarize_nn_reports_classification_calibration_and_open_set():
    frames = [
        {
            "label": "world",
            "nn": {"labels": {"world": 0.9, "map": 0.1}, "known": True, "ood_score": 0.1},
            "model": {"labels": ["world", "map", "dialog"]},
        },
        {
            "label": "map",
            "nn": {"labels": {"world": 0.8, "map": 0.2}, "known": True, "ood_score": 0.2},
            "model": {"labels": ["world", "map", "dialog"]},
        },
        {
            "label": "dialog",
            "nn": {"labels": {"world": 0.7, "dialog": 0.3}, "known": False, "ood_score": 0.8},
            "model": {"labels": ["world", "map", "dialog"]},
        },
        {
            "label": "light_cone_detail",
            "nn": {"labels": {"world": 0.6}, "known": False, "ood_score": 0.9},
            "model": {"labels": ["world", "map", "dialog"]},
        },
    ]

    summary = evaluator.summarize_nn(frames)

    assert summary["samples"] == 4
    assert summary["supported_samples"] == 3
    assert summary["unsupported_samples"] == 1
    assert summary["supported_top1_correct"] == 1
    assert summary["supported_top1_accuracy"] == 0.333333
    assert summary["supported_known_match_rate"] == 0.333333
    assert summary["per_class"]["world"] == {
        "samples": 1, "tp": 1, "fp": 2, "fn": 0, "precision": 0.333333, "recall": 1.0,
    }
    assert summary["per_class"]["map"]["recall"] == 0.0
    assert summary["per_class"]["dialog"]["precision"] is None
    assert summary["confusion_matrix"] == {
        "world": {"world": 1}, "map": {"world": 1}, "dialog": {"world": 1},
    }
    assert summary["calibration"]["top_label_brier"] == 0.38
    assert summary["calibration"]["ece"] == 0.533333
    assert summary["ood"]["supported_known_accept_rate"] == 0.666667
    assert summary["ood"]["supported_rejected"] == 1
    assert summary["ood"]["open_set_rejection_rate"] == 1.0
    assert summary["ood"]["open_set_false_accepts"] == 0


def test_summarize_nn_missing_model_metadata_disables_support_set_metrics():
    frames = [{
        "label": "world",
        "nn": {"labels": {"dialog": 0.4}, "known": False, "ood_score": 0.9},
    }]

    summary = evaluator.summarize_nn(frames)

    assert summary["model_labels_source"] == "missing_model_labels"
    assert summary["model_labels"] == []
    assert summary["metrics_available"] is False
    assert summary["valid_prediction_samples"] == 1
    assert summary["metadata_unavailable_samples"] == 1
    assert summary["supported_samples"] is None
    assert summary["unsupported_samples"] is None
    assert summary["supported_top1_accuracy"] is None
    assert summary["calibration"]["top_label_brier"] is None
    assert summary["ood"]["open_set_rejection_rate"] is None


@pytest.mark.parametrize("labels", [
    {},
    {"world": 0.0},
    {"world": float("nan")},
    {"world": float("inf")},
    {"world": 10 ** 400},
    {"world": 1.01},
    {"world": -0.01},
    {"world": True},
    {"world": "0.8"},
])
def test_summarize_nn_rejects_empty_or_invalid_probabilities(labels):
    frames = [{
        "label": "world",
        "nn": {"labels": labels, "known": True, "ood_score": 0.1},
        "model": {"labels": ["world", "map"]},
    }]

    summary = evaluator.summarize_nn(frames)

    assert summary["samples"] == 1
    assert summary["valid_prediction_samples"] == 0
    assert summary["invalid_prediction_samples"] == 1
    assert summary["supported_samples"] == 0
    assert summary["supported_top1_accuracy"] is None
    assert summary["calibration"]["top_label_brier"] is None
    assert summary["calibration"]["ece"] is None
    assert summary["frames"][0]["predicted"] is None
    assert summary["frames"][0]["prediction_error"] in {
        "empty_nn_labels", "invalid_nn_probability",
    }


@pytest.mark.parametrize(("known", "ood_score", "error"), [
    ("true", 0.1, "invalid_nn_known_flag"),
    (True, 10 ** 400, "invalid_nn_ood_score"),
    (True, -0.1, "invalid_nn_ood_score"),
    (True, "0.1", "invalid_nn_ood_score"),
])
def test_summarize_nn_rejects_invalid_known_or_ood(known, ood_score, error):
    frames = [{
        "label": "world",
        "nn": {"labels": {"world": 0.9}, "known": known, "ood_score": ood_score},
        "model": {"labels": ["world", "map"]},
    }]

    summary = evaluator.summarize_nn(frames)

    assert summary["invalid_prediction_samples"] == 1
    assert summary["frames"][0]["prediction_error"] == error
    assert summary["supported_top1_accuracy"] is None


def test_summarize_nn_accepts_non_normalized_top_k_probabilities():
    frames = [{
        "label": "world",
        "nn": {"labels": {"world": 0.6, "map": 0.3}, "known": True, "ood_score": 0.1},
        "model": {"labels": ["world", "map"]},
    }]

    summary = evaluator.summarize_nn(frames)

    assert summary["invalid_prediction_samples"] == 0
    assert summary["supported_top1_accuracy"] == 1.0
    assert summary["frames"][0]["confidence"] == 0.6


def test_summarize_nn_rejects_prediction_outside_model_metadata():
    frames = [{
        "label": "world",
        "nn": {"labels": {"dialog": 0.9}, "known": True, "ood_score": 0.1},
        "model": {"labels": ["world", "map"]},
    }]

    summary = evaluator.summarize_nn(frames)

    assert summary["invalid_prediction_samples"] == 1
    assert summary["frames"][0]["prediction_error"] == "nn_label_outside_model_metadata"
    assert summary["supported_top1_accuracy"] is None


def test_summarize_nn_inconsistent_model_metadata_disables_metrics():
    frames = [
        {
            "label": "world",
            "nn": {"labels": {"world": 0.9}, "known": True, "ood_score": 0.1},
            "model": {"labels": ["world", "map"]},
        },
        {
            "label": "map",
            "nn": {"labels": {"map": 0.9}, "known": True, "ood_score": 0.1},
            "model": {"labels": ["world", "dialog"]},
        },
    ]

    summary = evaluator.summarize_nn(frames)

    assert summary["model_labels_source"] == "inconsistent_model_labels"
    assert summary["metrics_available"] is False
    assert summary["supported_samples"] is None
    assert summary["per_class"] == {}


def test_summarize_nn_counts_unsupported_known_prediction_as_false_accept():
    frames = [{
        "label": "light_cone_detail",
        "nn": {"labels": {"world": 0.9}, "known": True, "ood_score": 0.1},
        "model": {"labels": ["world", "map"]},
    }]

    summary = evaluator.summarize_nn(frames)

    assert summary["unsupported_samples"] == 1
    assert summary["ood"]["open_set_rejection_rate"] == 0.0
    assert summary["ood"]["open_set_false_accepts"] == 1


def test_summarize_nn_empty_input_has_no_rates():
    summary = evaluator.summarize_nn([])

    assert summary["samples"] == 0
    assert summary["supported_top1_accuracy"] is None
    assert summary["ood"]["open_set_rejection_rate"] is None


def test_cli_writes_report_and_applies_optional_gate(tmp_path, monkeypatch, capsys):
    image = tmp_path / "world.png"
    digest = write_image(image)
    manifest = tmp_path / "manifest.json"
    write_manifest(manifest, [sample(image, "world", digest)])
    out = tmp_path / "evaluation.json"
    monkeypatch.setattr(evaluator, "evaluate_samples", lambda *args, **kwargs: [{
        "label": "world", "path": str(image), "sha256": digest,
        "screen_id": "dialog", "known": True, "confidence": 0.7, "wall_ms": 5.0,
        "nn": {"labels": {"world": 0.8, "dialog": 0.2}, "known": False, "ood_score": 0.6},
        "model": {"labels": ["world", "dialog"]},
    }])

    code = evaluator.main([
        "--manifest", str(manifest), "--out", str(out), "--min-known-rate", "1.0",
    ])

    report = json.loads(out.read_text(encoding="utf-8"))
    assert code == 1
    assert report["gate_passed"] is False
    assert report["summary"]["known_match_rate"] == 0.0
    assert report["nn_summary"]["supported_top1_accuracy"] == 1.0
    assert report["nn_summary"]["supported_known_match_rate"] == 0.0
    assert report["nn_summary"]["ood"]["supported_rejected"] == 1
    assert report["input_controller_created"] is False
    assert report["keyboard_mouse_input_sent"] is False
    assert report["corpus_created"] is False
    output = capsys.readouterr().out
    assert "known_match_rate" in output
    assert "nn_summary" in output
