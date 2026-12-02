from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from astralpilot.perception.image_hash import perceptual_hash
from scripts import materialize_map_training_dataset as materializer

ROUND_ID = "objective_025_map_blind_baseline"
SPLIT_REL = "data/reports/objective_rounds/objective_025_map_blind_baseline/split_manifest.json"
LEDGER_REL = "data/reports/objective_rounds.jsonl"
OUT_REL = "data/reports/objective_rounds/objective_028_map_dataset"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _image(path: Path, seed: int) -> dict[str, object]:
    path.parent.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    image = rng.integers(0, 256, size=(108, 192, 3), dtype=np.uint8)
    ok, encoded = cv2.imencode(".png", image)
    assert ok
    path.write_bytes(encoded.tobytes())
    data = path.read_bytes()
    return {
        "path": path,
        "sha256": _sha(data),
        "perceptual_hash": int(perceptual_hash(image)),
        "width": 192,
        "height": 108,
        "bytes": data,
    }


def _entry(root: Path, relative: str, seed: int) -> dict[str, object]:
    frame = _image(root / relative, seed)
    return {
        "path": relative,
        "label": "map",
        "source_kind": "window_capture",
        "sha256": frame["sha256"],
        "perceptual_hash": frame["perceptual_hash"],
        "width": frame["width"],
        "height": frame["height"],
        "bytes": frame["bytes"],
    }


def _write_rows(root: Path, rows: list[dict[str, str]]) -> None:
    path = root / "labels.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["filename", "screen_id", "labels", "split", "source"])
        writer.writeheader()
        writer.writerows(rows)


def _copy(frame: dict[str, object], root: Path, filename: str) -> str:
    target = root / "images" / filename
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(frame["bytes"])
    return filename


def _make_project(
    root: Path,
    *,
    cross_split: bool = True,
    duplicate_train: bool = False,
    conflicting_labels: bool = False,
    holdout_copy: bool = False,
    seen_near: bool = False,
    escaping_filename: bool = False,
) -> dict[str, object]:
    train = [_entry(root, "data/split/train_00.png", 1), _entry(root, "data/split/train_01.png", 2)]
    seen = [_entry(root, "data/split/seen_00.png", 3), _entry(root, "data/split/seen_01.png", 4)]
    holdout = _entry(root, "data/split/holdout.png", 5)
    holdout["source_kind"] = "offline_image"
    source_manifest = root / "data/source/holdout_manifest.json"
    source_manifest.parent.mkdir(parents=True, exist_ok=True)
    source_manifest.write_text(json.dumps({
        "schema_version": 1,
        "frames": [{
            "path": holdout["path"],
            "label": holdout["label"],
            "source_kind": holdout["source_kind"],
            "sha256": holdout["sha256"],
        }],
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    holdout["source_manifest"] = source_manifest.relative_to(root).as_posix()
    holdout["source_manifest_sha256"] = _sha(source_manifest.read_bytes())
    model = root / "assets/models/uinet.pt"
    ood = root / "assets/models/uinet_ood.npz"
    model.parent.mkdir(parents=True, exist_ok=True)
    model.write_bytes(b"model")
    ood.write_bytes(b"ood")
    live = train + seen
    split = {
        "schema_version": 1,
        "round_id": ROUND_ID,
        "target": "map",
        "near_duplicate_threshold": 5,
        "train": [{k: v for k, v in frame.items() if k != "bytes"} for frame in train],
        "seen_control": [{k: v for k, v in frame.items() if k != "bytes"} for frame in seen],
        "holdout": [{k: v for k, v in holdout.items() if k != "bytes"}],
        "live_pairwise_hamming": [
            [int(a["perceptual_hash"] ^ b["perceptual_hash"]).bit_count() for b in live]
            for a in live
        ],
        "holdout_to_live_hamming": [
            int(frame["perceptual_hash"] ^ holdout["perceptual_hash"]).bit_count()
            for frame in live
        ],
        "holdout_excluded_from_training_roots": True,
        "production_baseline": {
            "model": "assets/models/uinet.pt",
            "model_sha256": _sha(model.read_bytes()),
            "ood": "assets/models/uinet_ood.npz",
            "ood_sha256": _sha(ood.read_bytes()),
        },
        "safety": {
            "learning_first": True,
            "game_window_connected": False,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
        },
    }
    split_path = root / SPLIT_REL
    split_path.parent.mkdir(parents=True, exist_ok=True)
    split_path.write_text(json.dumps(split, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    ledger = root / LEDGER_REL
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text(json.dumps({
        "record_type": "round",
        "round_id": ROUND_ID,
        "sequence": 25,
        "result": "passed",
        "artifacts": [{"path": SPLIT_REL, "sha256": _sha(split_path.read_bytes())}],
    }, ensure_ascii=False) + "\n", encoding="utf-8")

    source = root / "data/dataset"
    rows: list[dict[str, str]] = []
    for frame in train + seen:
        filename = _copy(frame, source, f"{frame['sha256']}.png")
        rows.append({"filename": filename, "screen_id": "map", "labels": "map", "split": "train", "source": "synthetic"})
    normal = _image(source / "images/normal.png", 10)
    rows.append({"filename": "normal.png", "screen_id": "mail", "labels": "mail", "split": "train", "source": "synthetic"})
    validation = _image(source / "images/validation.png", 11)
    rows.append({"filename": "validation.png", "screen_id": "mail", "labels": "mail", "split": "val", "source": "synthetic"})
    if cross_split:
        filename = _copy(normal, source, "normal_val_alias.png")
        rows.append({"filename": filename, "screen_id": "mail", "labels": "mail", "split": "val", "source": "synthetic"})
    if duplicate_train:
        filename = _copy(normal, source, "normal_train_alias.png")
        rows.append({"filename": filename, "screen_id": "mail", "labels": "mail", "split": "train", "source": "synthetic"})
    if conflicting_labels:
        filename = _copy(normal, source, "normal_conflict.png")
        rows.append({"filename": filename, "screen_id": "world", "labels": "world", "split": "train", "source": "synthetic"})
    if holdout_copy:
        filename = _copy(holdout, source, "holdout_copy.png")
        rows.append({"filename": filename, "screen_id": "map", "labels": "map", "split": "train", "source": "fixture"})
    if seen_near:
        image = cv2.imdecode(np.frombuffer(seen[0]["bytes"], dtype=np.uint8), cv2.IMREAD_COLOR)
        image[0, 0] = image[0, 0] ^ 1
        target = source / "images/seen_near.png"
        ok, encoded = cv2.imencode(".png", image)
        assert ok
        target.write_bytes(encoded.tobytes())
        assert int(perceptual_hash(image) ^ int(seen[0]["perceptual_hash"])).bit_count() <= 5
        rows.append({"filename": "seen_near.png", "screen_id": "map", "labels": "map", "split": "train", "source": "fixture"})
    if escaping_filename:
        external = _image(root / "external/escape.png", 13)
        assert external["path"].is_file()
        rows.append({
            "filename": "../../../external/escape.png",
            "screen_id": "map",
            "labels": "map",
            "split": "train",
            "source": "fixture",
        })
    _write_rows(source, rows)

    replay = root / "data/jsonl_finetune_prod"
    replay_frame = _image(replay / "images/replay.png", 12)
    _write_rows(replay, [{
        "filename": "replay.png",
        "screen_id": "world",
        "labels": "world",
        "split": "train",
        "source": "jsonl:human",
    }])
    return {
        "root": root,
        "train": train,
        "seen": seen,
        "holdout": holdout,
        "normal": normal,
        "validation": validation,
        "replay": replay_frame,
    }


def _run(root: Path, out: str = OUT_REL):
    return materializer.materialize(
        root=root,
        source_root="data/dataset",
        replay_root="data/jsonl_finetune_prod",
        split_manifest=SPLIT_REL,
        round_id=ROUND_ID,
        out_root=out,
    )


def test_materializes_duplicate_safe_roots_and_preserves_sources(tmp_path: Path) -> None:
    _make_project(tmp_path, cross_split=True, duplicate_train=True, holdout_copy=True, seen_near=True)
    source_before = materializer._tree_digest(tmp_path, tmp_path / "data/dataset")[0]
    replay_before = materializer._tree_digest(tmp_path, tmp_path / "data/jsonl_finetune_prod")[0]
    output, report = _run(tmp_path)
    assert output.is_dir()
    assert report["counts"] == {
        "source_records": 11,
        "train": 3,
        "val": 2,
        "control": 2,
        "removed_train_aliases": 2,
        "removed_duplicate_aliases": 0,
        "holdout_excluded": 1,
        "seen_control_near_duplicate_excluded": 1,
    }
    assert report["cross_split_aliases_after"] == 0
    assert report["safety"]["source_modified"] is False
    assert materializer._tree_digest(tmp_path, tmp_path / "data/dataset")[0] == source_before
    assert materializer._tree_digest(tmp_path, tmp_path / "data/jsonl_finetune_prod")[0] == replay_before
    assert (output / "train/labels.csv").is_file()
    assert (output / "val/labels.csv").is_file()
    assert (output / "control/labels.csv").is_file()
    assert (output / "materialization_report.json").is_file()
    control_rows = list(csv.DictReader((output / "control/labels.csv").open(encoding="utf-8", newline="")))
    assert {row["split"] for row in control_rows} == {"control"}
    assert all(row["source"] == "split_seen_control_verification_only" for row in control_rows)
    assert all(item["root"].startswith("data/reports/objective_rounds/objective_028_map_dataset/") for item in report["roots"].values())
    assert all(item["root"] != "data/reports/objective_rounds/objective_028_map_dataset/control" for item in report["roots"].values() if item["frames"] == 3)


def test_cross_split_alias_keeps_validation_and_removes_all_train_aliases(tmp_path: Path) -> None:
    project = _make_project(tmp_path, cross_split=True, duplicate_train=True)
    _, report = _run(tmp_path)
    assert len(report["removed_train_aliases"]) == 2
    assert {item["reason"] for item in report["removed_train_aliases"]} == {"cross_split_sha_keep_val"}
    val_rows = list(csv.DictReader((tmp_path / OUT_REL / "val/labels.csv").open(encoding="utf-8", newline="")))
    assert len(val_rows) == 2
    assert {row["source_sha256"] for row in val_rows} == {project["normal"]["sha256"], project["validation"]["sha256"]}


def test_same_split_duplicate_alias_is_excluded(tmp_path: Path) -> None:
    _make_project(tmp_path, cross_split=False, duplicate_train=True)
    _, report = _run(tmp_path)
    assert report["counts"]["removed_duplicate_aliases"] == 1
    assert report["counts"]["train"] == 4


def test_conflicting_duplicate_labels_are_rejected(tmp_path: Path) -> None:
    _make_project(tmp_path, cross_split=False, conflicting_labels=True)
    with pytest.raises(ValueError, match="同 SHA 异标签"):
        _run(tmp_path)


def test_holdout_and_seen_control_near_duplicates_are_excluded(tmp_path: Path) -> None:
    _make_project(tmp_path, cross_split=False, holdout_copy=True, seen_near=True)
    _, report = _run(tmp_path)
    assert report["counts"]["holdout_excluded"] == 1
    assert report["counts"]["seen_control_near_duplicate_excluded"] == 1
    assert report["counts"]["control"] == 2


def test_csv_filename_escape_is_rejected(tmp_path: Path) -> None:
    _make_project(tmp_path, escaping_filename=True)
    with pytest.raises(ValueError, match="上级组件|逃逸"):
        _run(tmp_path)


def test_output_overwrite_is_rejected(tmp_path: Path) -> None:
    _make_project(tmp_path)
    _run(tmp_path)
    with pytest.raises(FileExistsError, match="拒绝覆盖"):
        _run(tmp_path)


def test_output_outside_root_is_rejected(tmp_path: Path) -> None:
    _make_project(tmp_path)
    with pytest.raises(ValueError, match="上级组件|路径越界"):
        _run(tmp_path, "../outside.json")


def test_cli_requires_dry_run(tmp_path: Path) -> None:
    _make_project(tmp_path)
    with pytest.raises(SystemExit) as exc:
        materializer.main([
            "--root", str(tmp_path),
            "--source-root", "data/dataset",
            "--replay-root", "data/jsonl_finetune_prod",
            "--split-manifest", SPLIT_REL,
            "--out-root", OUT_REL,
        ])
    assert exc.value.code == 2
