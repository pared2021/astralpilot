"""用户真实截图受控训练入口测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import train_user_screenshot_model as trainer


@pytest.fixture(autouse=True)
def isolated_lock(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(trainer, "TRAIN_LOCK", tmp_path / "train.lock")


def allow_preflight(dataset_path: Path):
    def fake_preflight(*args, **kwargs):
        return {
            "allowed_to_train": True,
            "blocking_checks": [],
            "dataset_path": str(dataset_path),
            "checks": [],
        }
    return fake_preflight


def fake_train(roots, cfg, **kwargs):
    out = Path(cfg.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "uinet.pt").write_bytes(b"model")
    (out / "train_report.json").write_text(json.dumps({
        "schema_version": 1,
        "validation_coverage": {"ok": True},
        "val": {"f1_macro": 0.9},
    }), encoding="utf-8")
    return {"checkpoint": str(out / "uinet.pt"), "val": {"f1_macro": 0.9}}


def test_blocked_preflight_never_calls_train(tmp_path: Path, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(trainer, "preflight_user_screenshot_training", lambda *a, **k: {
        "allowed_to_train": False,
        "blocking_checks": ["real_independent_corpus"],
        "dataset_path": None,
        "checks": [],
    })
    monkeypatch.setattr(trainer, "train", lambda *a, **k: calls.append((a, k)))
    model_dir = tmp_path / "model"

    report = trainer.train_user_screenshot_model(
        tmp_path,
        dataset_build_report=tmp_path / "build.json",
        evaluation_report=tmp_path / "evaluation.json",
        model_dir=model_dir,
        out_report=tmp_path / "training.json",
    )

    assert report["status"] == "preflight_blocked"
    assert report["model_trained"] is False
    assert calls == []
    assert not model_dir.exists()
    assert trainer.training_exit_code(report) == 1


def test_allowed_preflight_trains_in_staging_and_publishes(tmp_path: Path, monkeypatch) -> None:
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    calls = []
    monkeypatch.setattr(trainer, "preflight_user_screenshot_training", allow_preflight(dataset))

    def recording_train(roots, cfg, **kwargs):
        calls.append((roots, cfg, kwargs))
        return fake_train(roots, cfg, **kwargs)

    monkeypatch.setattr(trainer, "train", recording_train)
    model_dir = tmp_path / "model"

    report = trainer.train_user_screenshot_model(
        tmp_path,
        dataset_build_report=tmp_path / "build.json",
        evaluation_report=tmp_path / "evaluation.json",
        model_dir=model_dir,
        out_report=tmp_path / "training.json",
        epochs=3,
        device="cpu",
    )

    assert report["status"] == "trained"
    assert report["model_trained"] is True
    assert calls[0][0] == [str(dataset)]
    assert calls[0][1].require_val_coverage is True
    assert calls[0][1].epochs == 3
    assert calls[0][1].device == "cpu"
    assert Path(calls[0][1].out_dir) != model_dir
    assert (model_dir / "uinet.pt").is_file()
    assert (model_dir / "train_report.json").is_file()
    assert not Path(calls[0][1].out_dir).exists()
    assert trainer.training_exit_code(report) == 0


def test_training_failure_cleans_staging_and_target(tmp_path: Path, monkeypatch) -> None:
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    monkeypatch.setattr(trainer, "preflight_user_screenshot_training", allow_preflight(dataset))
    staging = []

    def failing_train(roots, cfg, **kwargs):
        out = Path(cfg.out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "partial").write_text("partial", encoding="utf-8")
        staging.append(out)
        raise RuntimeError("training failed")

    monkeypatch.setattr(trainer, "train", failing_train)
    model_dir = tmp_path / "model"

    report = trainer.train_user_screenshot_model(
        tmp_path,
        dataset_build_report=tmp_path / "build.json",
        evaluation_report=tmp_path / "evaluation.json",
        model_dir=model_dir,
        out_report=tmp_path / "training.json",
    )

    assert report["status"] == "training_failed"
    assert report["model_trained"] is False
    assert "training failed" in report["error"]
    assert not model_dir.exists()
    assert not staging[0].exists()


def test_existing_model_directory_is_not_overwritten(tmp_path: Path, monkeypatch) -> None:
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    model_dir = tmp_path / "model"
    model_dir.mkdir()
    (model_dir / "keep.txt").write_text("keep", encoding="utf-8")
    monkeypatch.setattr(trainer, "preflight_user_screenshot_training", allow_preflight(dataset))

    with pytest.raises(FileExistsError, match="模型目录"):
        trainer.train_user_screenshot_model(
            tmp_path,
            dataset_build_report=tmp_path / "build.json",
            evaluation_report=tmp_path / "evaluation.json",
            model_dir=model_dir,
            out_report=tmp_path / "training.json",
        )

    assert (model_dir / "keep.txt").read_text(encoding="utf-8") == "keep"
