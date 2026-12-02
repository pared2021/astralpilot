from __future__ import annotations

import csv
import json
from pathlib import Path

import cv2
import numpy as np
import pytest
import torch

from scripts import validate_map_training_input as preflight

OUT = "data/reports/preflight.json"


def _image(path: Path, seed: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    ok, encoded = cv2.imencode(".png", rng.integers(0, 256, size=(32, 48, 3), dtype=np.uint8))
    assert ok
    path.write_bytes(encoded.tobytes())


def _rows(root: Path, split: str, rows: list[dict[str, str]]) -> None:
    path = root / "dataset" / split / "labels.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["filename", "screen_id", "labels", "split", "source"])
        writer.writeheader()
        writer.writerows(rows)


def _project(tmp_path: Path, *, outside_label: bool = False, missing_image: bool = False, bad_control_split: bool = False, escaping_filename: bool = False) -> None:
    _image(tmp_path / "dataset/train/images/a.png", 1)
    _image(tmp_path / "dataset/train/images/b.png", 2)
    _image(tmp_path / "dataset/val/images/c.png", 3)
    _image(tmp_path / "dataset/control/images/d.png", 4)
    train_rows = [
        {"filename": "a.png", "screen_id": "map", "labels": "login" if outside_label else "map", "split": "train", "source": "fixture"},
        {"filename": "b.png", "screen_id": "mail", "labels": "mail", "split": "train", "source": "fixture"},
    ]
    if escaping_filename:
        _image(tmp_path / "external/escape.png", 9)
        train_rows[0]["filename"] = "../../../external/escape.png"
    _rows(tmp_path, "train", train_rows)
    _rows(tmp_path, "val", [
        {"filename": "c.png", "screen_id": "map", "labels": "map", "split": "val", "source": "fixture"},
    ])
    _rows(tmp_path, "control", [
        {"filename": "d.png", "screen_id": "map", "labels": "map", "split": "train" if bad_control_split else "control", "source": "fixture"},
    ])
    model = tmp_path / "model.pt"
    torch.save({"labels": ["map", "mail"]}, model)
    if missing_image:
        (tmp_path / "dataset/train/images/a.png").unlink()


def _run(tmp_path: Path):
    return preflight.validate_map_training_input(
        root=tmp_path,
        dataset_root="dataset",
        model="model.pt",
        out_report=OUT,
    )


def test_frozen_split_consumption_passes_and_excludes_control(tmp_path: Path) -> None:
    _project(tmp_path)
    output, report = _run(tmp_path)
    assert output.is_file()
    assert report["status"] == "passed"
    assert report["roots"]["train"]["csv_rows"] == 2
    assert report["roots"]["train"]["dataset_items"] == 2
    assert report["roots"]["val"]["dataset_items"] == 1
    assert report["roots"]["control"]["dataset_items"] == 1
    assert report["control_leakage"] == {"train": [], "val": []}
    assert report["safety"]["model_trained"] is False


def test_model_label_coverage_gap_fails_closed(tmp_path: Path) -> None:
    _project(tmp_path, outside_label=True)
    _, report = _run(tmp_path)
    assert report["status"] == "failed"
    assert report["roots"]["train"]["dataset_items"] == 1
    assert report["roots"]["train"]["outside_model_labels"] == ["login"]
    assert report["roots"]["train"]["rows_with_no_model_labels"] == 1
    assert any("标签覆盖缺口" in error for error in report["errors"])


def test_missing_image_fails_path_contract(tmp_path: Path) -> None:
    _project(tmp_path, missing_image=True)
    _, report = _run(tmp_path)
    assert report["status"] == "failed"
    assert report["roots"]["train"]["dataset_items"] == 1
    assert len(report["roots"]["train"]["missing_paths"]) == 1


def test_control_split_contract_is_enforced(tmp_path: Path) -> None:
    _project(tmp_path, bad_control_split=True)
    with pytest.raises(ValueError, match="split 不是 control"):
        _run(tmp_path)


def test_csv_filename_escape_is_rejected(tmp_path: Path) -> None:
    _project(tmp_path, escaping_filename=True)
    with pytest.raises(ValueError, match="上级组件|逃逸"):
        _run(tmp_path)


@pytest.mark.skipif(preflight.os.name != "nt", reason="Windows junction regression")
def test_input_image_junction_is_rejected_before_resolve(tmp_path: Path) -> None:
    import subprocess

    _project(tmp_path)
    images = tmp_path / "dataset/train/images"
    real = tmp_path / "real_train_images"
    images.rename(real)
    result = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(images), str(real)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    try:
        with pytest.raises(ValueError, match="reparse point"):
            _run(tmp_path)
    finally:
        subprocess.run(["cmd", "/c", "rmdir", str(images)], capture_output=True, check=False)
        real.rename(images)


def test_output_overwrite_is_rejected(tmp_path: Path) -> None:
    _project(tmp_path)
    _run(tmp_path)
    with pytest.raises(FileExistsError, match="拒绝覆盖"):
        _run(tmp_path)


def test_cli_requires_dry_run(tmp_path: Path) -> None:
    _project(tmp_path)
    with pytest.raises(SystemExit) as exc:
        preflight.main([
            "--root", str(tmp_path),
            "--dataset-root", "dataset",
            "--model", "model.pt",
            "--out-report", OUT,
        ])
    assert exc.value.code == 2


def test_report_is_valid_json(tmp_path: Path) -> None:
    _project(tmp_path)
    output, _ = _run(tmp_path)
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["mode"] == "frozen_map_training_input_preflight"
