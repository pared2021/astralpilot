from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from astralpilot.perception.image_hash import perceptual_hash
from scripts import finetune_map_holdout as dry

ROUND_ID = "objective_025_map_blind_baseline"
SPLIT_REL = "data/reports/objective_rounds/objective_025_map_blind_baseline/split_manifest.json"
LEDGER_REL = "data/reports/objective_rounds.jsonl"
OUT_REL = "data/reports/objective_rounds/objective_027_map_holdout_finetune/train_plan.json"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_image(path: Path, seed: int) -> dict[str, object]:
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


def _entry(root: Path, relative: str, label: str, source_kind: str, seed: int) -> dict[str, object]:
    frame = _write_image(root / relative, seed)
    return {
        "path": relative,
        "label": label,
        "source_kind": source_kind,
        "sha256": frame["sha256"],
        "perceptual_hash": frame["perceptual_hash"],
        "width": frame["width"],
        "height": frame["height"],
        "bytes": frame["bytes"],
    }


def _write_csv(root: Path, rows: list[dict[str, str]]) -> None:
    path = root / "data/train/labels.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["filename", "screen_id", "labels", "split", "source"])
        writer.writeheader()
        writer.writerows(rows)


def _make_project(
    root: Path,
    *,
    duplicate_alias: bool = False,
    conflicting_duplicate: bool = False,
    duplicate_path: bool = False,
    holdout_in_train: bool = False,
    near_holdout: bool = False,
    wrong_round: bool = False,
    bad_source: bool = False,
    missing_split_train: bool = False,
    val_row: bool = False,
    cross_split_alias: bool = False,
    unknown_split: bool = False,
    near_seen: bool = False,
    control_overlap: bool = False,
    escaping_filename: bool = False,
) -> dict[str, object]:
    train = [
        _entry(root, "data/split/train_00.png", "map", "window_capture", 1),
        _entry(root, "data/split/train_01.png", "map", "window_capture", 2),
    ]
    seen = [
        _entry(root, "data/split/seen_00.png", "map", "window_capture", 3),
        _entry(root, "data/split/seen_01.png", "map", "window_capture", 4),
    ]
    holdout = _entry(root, "data/split/holdout.png", "map", "offline_image", 5)
    source_manifest = root / "data/source/holdout_manifest.json"
    source_manifest.parent.mkdir(parents=True, exist_ok=True)
    source_payload = {
        "schema_version": 1,
        "frames": [{
            "path": holdout["path"],
            "label": holdout["label"],
            "source_kind": holdout["source_kind"],
            "sha256": holdout["sha256"],
        }],
    }
    source_manifest.write_text(json.dumps(source_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    holdout["source_manifest"] = source_manifest.relative_to(root).as_posix()
    holdout["source_manifest_sha256"] = _sha(source_manifest.read_bytes())
    if bad_source:
        source_manifest.write_text('{"schema_version": 1, "frames": []}\n', encoding="utf-8")

    model = root / "assets/models/uinet.pt"
    ood = root / "assets/models/uinet_ood.npz"
    model.parent.mkdir(parents=True, exist_ok=True)
    model.write_bytes(b"dry-run-model")
    ood.write_bytes(b"dry-run-ood")
    live = train + seen
    pairwise = [
        [int(a["perceptual_hash"] ^ b["perceptual_hash"]).bit_count() for b in live]
        for a in live
    ]
    holdout_distances = [
        int(frame["perceptual_hash"] ^ holdout["perceptual_hash"]).bit_count()
        for frame in live
    ]
    split = {
        "schema_version": 1,
        "round_id": "wrong_round" if wrong_round else ROUND_ID,
        "target": "map",
        "near_duplicate_threshold": 5,
        "train": [{k: v for k, v in frame.items() if k != "bytes"} for frame in train],
        "seen_control": [{k: v for k, v in frame.items() if k != "bytes"} for frame in seen],
        "holdout": [{k: v for k, v in holdout.items() if k != "bytes"}],
        "live_pairwise_hamming": pairwise,
        "holdout_to_live_hamming": holdout_distances,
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
    record = {
        "record_type": "round",
        "round_id": ROUND_ID,
        "sequence": 25,
        "result": "passed",
        "artifacts": [{"path": SPLIT_REL, "sha256": _sha(split_path.read_bytes())}],
    }
    ledger = root / LEDGER_REL
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")

    rows: list[dict[str, str]] = []
    for index, frame in enumerate(train + seen):
        if missing_split_train and index == 0:
            continue
        filename = f"{frame['sha256']}.png"
        target = root / "data/train/images" / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(frame["bytes"])
        rows.append({
            "filename": filename,
            "screen_id": "map",
            "labels": "map",
            "split": "train" if index < len(train) else "control",
            "source": "jsonl:human",
        })
    replay = _write_image(root / "data/train/images/replay.png", 10)
    rows.append({
        "filename": "replay.png",
        "screen_id": "mail",
        "labels": "mail",
        "split": "train",
        "source": "synthetic",
    })
    if duplicate_alias or conflicting_duplicate:
        alias = root / "data/train/images/replay_alias.png"
        alias.write_bytes(replay["path"].read_bytes())
        rows.append({
            "filename": "replay_alias.png",
            "screen_id": "mail",
            "labels": "world" if conflicting_duplicate else "mail",
            "split": "train",
            "source": "synthetic",
        })
    if duplicate_path:
        rows.append(dict(rows[-1]))
    if val_row:
        validation = _write_image(root / "data/train/images/validation.png", 11)
        assert validation["path"].is_file()
        rows.append({
            "filename": "validation.png",
            "screen_id": "mail",
            "labels": "mail",
            "split": "val",
            "source": "synthetic",
        })
    if cross_split_alias:
        alias = root / "data/train/images/replay_val_alias.png"
        alias.write_bytes(replay["path"].read_bytes())
        rows.append({
            "filename": "replay_val_alias.png",
            "screen_id": "mail",
            "labels": "mail",
            "split": "val",
            "source": "synthetic",
        })
    if unknown_split:
        rows.append({
            "filename": "replay.png",
            "screen_id": "mail",
            "labels": "mail",
            "split": "test",
            "source": "synthetic",
        })
    if holdout_in_train:
        target = root / "data/train/images/holdout_copy.png"
        target.write_bytes(holdout["bytes"])
        rows.append({
            "filename": "holdout_copy.png",
            "screen_id": "map",
            "labels": "map",
            "split": "train",
            "source": "fixture",
        })
    if near_holdout:
        image = cv2.imdecode(np.frombuffer(holdout["bytes"], dtype=np.uint8), cv2.IMREAD_COLOR)
        image[0, 0] = image[0, 0] ^ 1
        target = root / "data/train/images/holdout_near.png"
        ok, encoded = cv2.imencode(".png", image)
        assert ok
        target.write_bytes(encoded.tobytes())
        assert int(perceptual_hash(image) ^ int(holdout["perceptual_hash"])).bit_count() <= 5
        rows.append({
            "filename": "holdout_near.png",
            "screen_id": "map",
            "labels": "map",
            "split": "train",
            "source": "fixture",
        })
    if near_seen:
        image = cv2.imdecode(np.frombuffer(seen[0]["bytes"], dtype=np.uint8), cv2.IMREAD_COLOR)
        image[0, 0] = image[0, 0] ^ 1
        target = root / "data/train/images/seen_near.png"
        ok, encoded = cv2.imencode(".png", image)
        assert ok
        target.write_bytes(encoded.tobytes())
        assert int(perceptual_hash(image) ^ int(seen[0]["perceptual_hash"])).bit_count() <= 5
        rows.append({
            "filename": "seen_near.png",
            "screen_id": "map",
            "labels": "map",
            "split": "train",
            "source": "fixture",
        })
    if control_overlap:
        target = root / "data/train/images/replay_control_alias.png"
        target.write_bytes(replay["bytes"])
        rows.append({
            "filename": target.name,
            "screen_id": "mail",
            "labels": "mail",
            "split": "control",
            "source": "fixture",
        })
    if escaping_filename:
        external = _write_image(root / "external/escape.png", 13)
        assert external["path"].is_file()
        rows.append({
            "filename": "../../../external/escape.png",
            "screen_id": "map",
            "labels": "map",
            "split": "train",
            "source": "fixture",
        })
    _write_csv(root, rows)
    return {"root": root, "train": train, "seen": seen, "holdout": holdout, "replay": replay}


def _run(root: Path, out: str = OUT_REL):
    return dry.build_plan(
        root=root,
        ledger_path=LEDGER_REL,
        round_id=ROUND_ID,
        split_manifest=SPLIT_REL,
        data_roots=["data/train"],
        out_plan=out,
    )


def test_dry_run_builds_filtered_plan_and_excludes_duplicate_alias(tmp_path: Path) -> None:
    _make_project(tmp_path, duplicate_alias=True)
    output, plan = _run(tmp_path)
    assert output.is_file()
    assert plan["holdout_leakage"] is False
    assert plan["counts"] == {
        "records_enumerated": 6,
        "train": 3,
        "excluded_seen_control": 2,
        "excluded_control": 2,
        "excluded_duplicate_sha": 1,
        "excluded_validation": 0,
        "holdout": 1,
        "split_train": 2,
        "split_seen_control": 2,
    }
    assert len(plan["excluded_duplicates"]) == 1
    assert plan["excluded_duplicates"][0]["reason"] == "duplicate_sha_alias"
    assert all(item["min_holdout_hamming"] > 5 for item in plan["train"])
    assert all(item["csv_split"] == "control" for item in plan["control"])
    assert all(item["csv_split"] == "train" for item in plan["train"])
    assert plan["safety"]["model_trained"] is False
    assert plan["safety"]["model_deployed"] is False
    assert plan["safety"]["game_window_connected"] is False
    assert plan["safety"]["input_controller_created"] is False
    assert plan["safety"]["keyboard_mouse_input_sent"] is False


def test_holdout_path_or_sha_is_rejected(tmp_path: Path) -> None:
    _make_project(tmp_path, holdout_in_train=True)
    with pytest.raises(ValueError, match="泄漏 holdout"):
        _run(tmp_path)


def test_holdout_phash_near_duplicate_is_rejected(tmp_path: Path) -> None:
    _make_project(tmp_path, near_holdout=True)
    with pytest.raises(ValueError, match="pHash"):
        _run(tmp_path)


def test_duplicate_path_is_rejected(tmp_path: Path) -> None:
    _make_project(tmp_path, duplicate_path=True)
    with pytest.raises(ValueError, match="路径重复"):
        _run(tmp_path)


def test_conflicting_duplicate_sha_is_rejected(tmp_path: Path) -> None:
    _make_project(tmp_path, conflicting_duplicate=True)
    with pytest.raises(ValueError, match="标签冲突"):
        _run(tmp_path)


def test_wrong_round_split_is_rejected(tmp_path: Path) -> None:
    _make_project(tmp_path, wrong_round=True)
    with pytest.raises(ValueError, match="round_id"):
        _run(tmp_path)


def test_source_chain_mismatch_is_rejected(tmp_path: Path) -> None:
    _make_project(tmp_path, bad_source=True)
    with pytest.raises(ValueError, match="manifest"):
        _run(tmp_path)


def test_missing_split_train_is_rejected(tmp_path: Path) -> None:
    _make_project(tmp_path, missing_split_train=True)
    with pytest.raises(ValueError, match="缺少预声明 train"):
        _run(tmp_path)


def test_csv_validation_row_is_excluded_from_train(tmp_path: Path) -> None:
    _make_project(tmp_path, val_row=True)
    _, plan = _run(tmp_path)
    assert plan["counts"]["excluded_validation"] == 1
    assert plan["counts"]["train"] == 3
    assert plan["excluded_validation"][0]["reason"] == "csv_split_val"
    assert all(item["csv_split"] == "train" for item in plan["train"])


def test_cross_split_sha_alias_is_rejected(tmp_path: Path) -> None:
    _make_project(tmp_path, cross_split_alias=True)
    with pytest.raises(ValueError, match="跨 split"):
        _run(tmp_path)


def test_unknown_csv_split_is_rejected(tmp_path: Path) -> None:
    _make_project(tmp_path, unknown_split=True)
    with pytest.raises(ValueError, match="split 必须"):
        _run(tmp_path)


def test_seen_control_phash_near_duplicate_is_rejected(tmp_path: Path) -> None:
    _make_project(tmp_path, near_seen=True)
    with pytest.raises(ValueError, match="seen-control pHash"):
        _run(tmp_path)


def test_control_sha_overlap_with_train_is_rejected(tmp_path: Path) -> None:
    _make_project(tmp_path, control_overlap=True)
    with pytest.raises(ValueError, match="control 与 train/val"):
        _run(tmp_path)


def test_csv_filename_escape_is_rejected(tmp_path: Path) -> None:
    _make_project(tmp_path, escaping_filename=True)
    with pytest.raises(ValueError, match="上级组件|逃逸"):
        _run(tmp_path)


def test_resolve_rejects_parent_traversal_before_access(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="上级组件"):
        dry._resolve(tmp_path, "../outside.png")


@pytest.mark.skipif(dry.os.name != "nt", reason="Windows junction regression")
def test_resolve_rejects_junction_before_resolve(tmp_path: Path) -> None:
    import subprocess

    real = tmp_path / "real"
    real.mkdir()
    frame = _write_image(real / "frame.png", 14)
    assert frame["path"].is_file()
    link = tmp_path / "link"
    result = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(real)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    try:
        with pytest.raises(ValueError, match="reparse point"):
            dry._resolve(tmp_path, "link/frame.png")
    finally:
        subprocess.run(["cmd", "/c", "rmdir", str(link)], capture_output=True, check=False)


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
        dry.main([
            "--root", str(tmp_path),
            "--split-manifest", SPLIT_REL,
            "--out-plan", OUT_REL,
        ])
    assert exc.value.code == 2
