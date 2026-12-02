from __future__ import annotations

import csv
import json
from pathlib import Path

import cv2
import numpy as np
import pytest
import torch

from scripts import audit_map_label_policy as policy

OUT = "data/reports/policy.json"
PREFLIGHT = "data/reports/preflight.json"


def _image(path: Path, seed: int) -> np.ndarray:
    path.parent.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    image = rng.integers(0, 256, size=(32, 48, 3), dtype=np.uint8)
    ok, encoded = cv2.imencode(".png", image)
    assert ok
    path.write_bytes(encoded.tobytes())
    return image


def _rows(root: Path, split: str, rows: list[dict[str, str]]) -> None:
    path = root / "dataset" / split / "labels.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["filename", "screen_id", "labels", "split", "source"])
        writer.writeheader()
        writer.writerows(rows)


def _project(tmp_path: Path, *, mismatch: bool = False, escape: bool = False) -> None:
    first = _image(tmp_path / "dataset/train/images/a.png", 1)
    near = first.copy()
    near[0, 0] = near[0, 0] ^ 1
    ok, encoded = cv2.imencode(".png", near)
    assert ok
    (tmp_path / "dataset/train/images/g.png").write_bytes(encoded.tobytes())
    _image(tmp_path / "dataset/train/images/b.png", 2)
    _image(tmp_path / "dataset/train/images/c.png", 3)
    _image(tmp_path / "dataset/val/images/d.png", 4)
    _image(tmp_path / "dataset/val/images/e.png", 5)
    _image(tmp_path / "dataset/control/images/f.png", 6)
    train_rows = [
        {"filename": "a.png", "screen_id": "loading", "labels": "loading", "split": "train", "source": "synthetic"},
        {"filename": "g.png", "screen_id": "loading", "labels": "loading", "split": "train", "source": "synthetic"},
        {"filename": "b.png", "screen_id": "login", "labels": "login", "split": "train", "source": "window_capture"},
        {"filename": "c.png", "screen_id": "map", "labels": "map", "split": "train", "source": "synthetic"},
    ]
    if escape:
        _image(tmp_path / "external/escape.png", 7)
        train_rows[0]["filename"] = "../../../external/escape.png"
    _rows(tmp_path, "train", train_rows)
    _rows(tmp_path, "val", [
        {"filename": "d.png", "screen_id": "story_complete", "labels": "story_complete", "split": "val", "source": "synthetic"},
        {"filename": "e.png", "screen_id": "map", "labels": "map", "split": "val", "source": "synthetic"},
    ])
    _rows(tmp_path, "control", [
        {"filename": "f.png", "screen_id": "map", "labels": "map", "split": "control", "source": "fixture"},
    ])
    torch.save({"labels": ["map"]}, tmp_path / "model.pt")
    preflight = {
        "roots": {
            "train": {"rows_with_outside_labels": [{}] * (99 if mismatch else 3), "outside_model_labels": ["loading", "login"]},
            "val": {"rows_with_outside_labels": [{}], "outside_model_labels": ["story_complete"]},
            "control": {"rows_with_outside_labels": [], "outside_model_labels": []},
        }
    }
    path = tmp_path / PREFLIGHT
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(preflight), encoding="utf-8")


def _run(tmp_path: Path):
    return policy.audit_label_policy(
        root=tmp_path,
        dataset_root="dataset",
        model="model.pt",
        preflight_report=PREFLIGHT,
        out_policy=OUT,
    )


def _set_preflight_count(root: Path, split: str, value: object) -> None:
    path = root / PREFLIGHT
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["roots"][split]["rows_with_outside_labels"] = value
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_label_policy_audit_counts_groups_and_candidates(tmp_path: Path) -> None:
    _project(tmp_path)
    output, report = _run(tmp_path)
    assert output.is_file()
    assert report["audit_status"] == "passed"
    assert report["policy_status"] == "pending_user_confirmation"
    assert report["policy_applied"] is False
    assert report["labels"]["loading"]["frame_count"] == 2
    assert report["labels"]["loading"]["independent_group_count"] == 1
    assert report["labels"]["login"]["frame_count"] == 1
    assert report["labels"]["story_complete"]["split_counts"] == {"val": 1}
    assert report["labels"]["login"]["policy_candidates"][0]["action"] == "add_class"


def test_preflight_count_mismatch_fails(tmp_path: Path) -> None:
    _project(tmp_path, mismatch=True)
    _, report = _run(tmp_path)
    assert report["audit_status"] == "failed"
    assert any("缺口行数与 preflight 不一致" in error for error in report["errors"])


@pytest.mark.parametrize("value", [True, 1.0, "1", None, -1])
def test_preflight_count_rejects_non_integer_contract(tmp_path: Path, value: object) -> None:
    _project(tmp_path)
    _set_preflight_count(tmp_path, "val", value)
    _, report = _run(tmp_path)
    assert report["audit_status"] == "failed"
    assert any("val rows_with_outside_labels 必须是列表或非负整数" in error for error in report["errors"])


def test_csv_filename_escape_is_rejected(tmp_path: Path) -> None:
    _project(tmp_path, escape=True)
    with pytest.raises(ValueError, match="上级组件|逃逸"):
        _run(tmp_path)


def test_output_overwrite_is_rejected(tmp_path: Path) -> None:
    _project(tmp_path)
    _run(tmp_path)
    with pytest.raises(FileExistsError, match="拒绝覆盖"):
        _run(tmp_path)


def test_cli_requires_dry_run(tmp_path: Path) -> None:
    _project(tmp_path)
    with pytest.raises(SystemExit) as exc:
        policy.main([
            "--root", str(tmp_path),
            "--dataset-root", "dataset",
            "--model", "model.pt",
            "--preflight-report", PREFLIGHT,
            "--out-policy", OUT,
        ])
    assert exc.value.code == 2


def test_report_is_valid_json(tmp_path: Path) -> None:
    _project(tmp_path)
    output, _ = _run(tmp_path)
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["mode"] == "map_label_policy_audit"
