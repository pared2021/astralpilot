"""Materialize a duplicate-safe map dataset without training or modifying source roots."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import sys
import tempfile
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from scripts.finetune_map_holdout import (  # noqa: E402
    DEFAULT_ROUND_ID,
    DEFAULT_SPLIT,
    _OutputTarget,
    _directory_identity,
    _hamming,
    _inspect_image,
    _load_split,
    _reject_reparse_chain,
    _resolve,
    _sha256,
    _validate_split_frames,
    _write_json,
)


def _tree_digest(root: Path, data_root: Path, *, exclude: set[str] | None = None) -> tuple[str, list[dict[str, str]]]:
    excluded = exclude or set()
    entries: list[dict[str, str]] = []
    for path in sorted(data_root.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(data_root).as_posix()
        if relative in excluded:
            continue
        _reject_reparse_chain(root, path)
        entries.append({"path": relative, "sha256": _sha256(path.read_bytes())})
    payload = "\n".join(f"{item['path']}\0{item['sha256']}" for item in entries).encode("utf-8")
    return hashlib.sha256(payload).hexdigest(), entries


def _parse_labels(row: dict[str, str], source: Path, row_number: int) -> list[str]:
    raw = row.get("labels") or row.get("label") or row.get("screen_id") or ""
    names = [item.strip() for item in str(raw).replace("|", ";").split(";") if item.strip()]
    if not names:
        raise ValueError(f"{source}:{row_number} labels 为空")
    return sorted(set(names))


def _enumerate_source(root: Path, raw_root: str) -> list[dict[str, Any]]:
    data_root = _resolve(root, raw_root)
    _reject_reparse_chain(root, data_root)
    csv_path = data_root / "labels.csv"
    if not csv_path.is_file():
        raise FileNotFoundError(f"源数据根缺少 labels.csv：{data_root}")
    _reject_reparse_chain(root, csv_path)
    records: list[dict[str, Any]] = []
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or "filename" not in reader.fieldnames:
            raise ValueError(f"labels.csv 缺少 filename 列：{csv_path}")
        for row_number, row in enumerate(reader, start=2):
            filename = str(row.get("filename") or row.get("file") or "").strip()
            if not filename:
                raise ValueError(f"{csv_path}:{row_number} filename 为空")
            filename_path = Path(filename)
            if filename_path.is_absolute() or ".." in filename_path.parts:
                raise ValueError(f"{csv_path}:{row_number} filename 不得为绝对路径或包含上级组件")
            csv_split = str(row.get("split") or "").strip().lower()
            if csv_split not in {"train", "val"}:
                raise ValueError(f"{csv_path}:{row_number} split 必须是 train 或 val")
            candidate = data_root / "images" / filename
            if not candidate.exists():
                candidate = data_root / filename
            path = _resolve(root, candidate)
            if not path.is_relative_to(data_root):
                raise ValueError(f"{csv_path}:{row_number} filename 逃逸源数据根")
            inspected = _inspect_image(root, path)
            labels = _parse_labels(row, csv_path, row_number)
            source = str(row.get("source") or "unknown")
            records.append({
                **inspected,
                "labels": labels,
                "screen_id": str(row.get("screen_id") or labels[0]),
                "csv_split": csv_split,
                "source": source,
                "material_kind": "synthetic" if "synthetic" in source.lower() else "real",
                "source_root": data_root.relative_to(root).as_posix(),
                "source_csv": csv_path.relative_to(root).as_posix(),
                "source_row": row_number,
            })
    if not records:
        raise ValueError(f"源数据根没有记录：{data_root}")
    return records


def _dedupe(records: list[dict[str, Any]], split: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    kept: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    seen: dict[str, dict[str, Any]] = {}
    for record in records:
        previous = seen.get(record["sha256"])
        if previous is None:
            seen[record["sha256"]] = record
            kept.append(record)
            continue
        if previous["labels"] != record["labels"]:
            raise ValueError(
                f"{split} 同 SHA 异标签：{previous['path']} 与 {record['path']}"
            )
        removed.append({
            **record,
            "reason": "duplicate_sha_alias",
            "canonical_path": previous["path"],
        })
    return kept, removed


def _classify(
    records: list[dict[str, Any]],
    split_frames: dict[str, list[dict[str, Any]]],
    threshold: int,
) -> dict[str, Any]:
    seen_paths: dict[str, str] = {}
    by_sha: dict[str, dict[str, Any]] = {}
    for record in records:
        if record["path"] in seen_paths:
            raise ValueError(f"源记录路径重复：{record['path']} 与 {seen_paths[record['path']]}")
        seen_paths[record["path"]] = record["source_csv"]
        previous = by_sha.get(record["sha256"])
        if previous is not None and previous["labels"] != record["labels"]:
            raise ValueError(f"源记录同 SHA 异标签：{previous['path']} 与 {record['path']}")
        by_sha.setdefault(record["sha256"], record)

    required = {
        frame["sha256"]
        for key in ("train", "seen_control")
        for frame in split_frames[key]
    }
    missing = sorted(required - set(by_sha))
    if missing:
        raise ValueError(f"源数据缺少预声明 split 帧：{missing}")

    train = [record for record in records if record["csv_split"] == "train"]
    val = [record for record in records if record["csv_split"] == "val"]
    train_by_sha: dict[str, list[dict[str, Any]]] = {}
    val_by_sha: dict[str, dict[str, Any]] = {}
    for record in train:
        train_by_sha.setdefault(record["sha256"], []).append(record)
    for record in val:
        val_by_sha.setdefault(record["sha256"], record)
    removed_train_aliases: list[dict[str, Any]] = []
    for digest, val_record in val_by_sha.items():
        for train_record in train_by_sha.get(digest, []):
            removed_train_aliases.append({
                **train_record,
                "reason": "cross_split_sha_keep_val",
                "canonical_val_path": val_record["path"],
            })
    removed_paths = {record["path"] for record in removed_train_aliases}
    train = [record for record in train if record["path"] not in removed_paths]
    train, removed_train_duplicates = _dedupe(train, "train")
    val, removed_val_duplicates = _dedupe(val, "val")

    holdout = split_frames["holdout"]
    seen_control = split_frames["seen_control"]
    holdout_paths = {frame["path"] for frame in holdout}
    holdout_hashes = {frame["sha256"] for frame in holdout}
    seen_control_paths = {frame["path"] for frame in seen_control}
    seen_control_hashes = {frame["sha256"] for frame in seen_control}
    cleaned: dict[str, list[dict[str, Any]]] = {"train": [], "val": [], "control": []}
    holdout_excluded: list[dict[str, Any]] = []
    seen_near_excluded: list[dict[str, Any]] = []
    for record in [*train, *val]:
        holdout_distance = min(
            _hamming(record["perceptual_hash"], frame["perceptual_hash"]) for frame in holdout
        )
        if record["path"] in holdout_paths or record["sha256"] in holdout_hashes or holdout_distance <= threshold:
            holdout_excluded.append({
                **record,
                "reason": "holdout_leakage",
                "min_holdout_hamming": holdout_distance,
            })
            continue
        seen_distance = min(
            _hamming(record["perceptual_hash"], frame["perceptual_hash"]) for frame in seen_control
        )
        if record["path"] in seen_control_paths or record["sha256"] in seen_control_hashes:
            cleaned["control"].append({
                **record,
                "reason": "split_seen_control_verification_only",
                "min_seen_control_hamming": seen_distance,
            })
            continue
        if seen_distance <= threshold:
            seen_near_excluded.append({
                **record,
                "reason": "seen_control_phash_near_duplicate",
                "min_seen_control_hamming": seen_distance,
            })
            continue
        cleaned[record["csv_split"]].append(record)

    cleaned["control"], removed_control_duplicates = _dedupe(cleaned["control"], "control")
    removed_duplicates = [*removed_train_duplicates, *removed_val_duplicates, *removed_control_duplicates]
    train_hashes = {record["sha256"] for record in cleaned["train"]}
    val_hashes = {record["sha256"] for record in cleaned["val"]}
    control_hashes = {record["sha256"] for record in cleaned["control"]}
    cross_split = sorted(train_hashes & val_hashes)
    if cross_split:
        raise ValueError(f"派生后仍存在跨 split SHA-256：{cross_split}")
    if train_hashes & control_hashes or val_hashes & control_hashes:
        raise ValueError("seen-control 仍混入派生 train/val")
    return {
        "roots": cleaned,
        "removed_train_aliases": removed_train_aliases,
        "removed_duplicate_aliases": removed_duplicates,
        "holdout_excluded": holdout_excluded,
        "seen_control_near_duplicate_excluded": seen_near_excluded,
        "cross_split_aliases_after": 0,
    }


def _write_csv(path: Path, records: list[dict[str, Any]], split: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "filename", "screen_id", "labels", "split", "source", "source_path", "source_sha256",
        "perceptual_hash", "source_csv", "source_row", "processing",
    ]
    with path.open("x", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for record in records:
            writer.writerow({
                "filename": f"{record['sha256']}.png",
                "screen_id": record["screen_id"],
                "labels": ";".join(record["labels"]),
                "split": split,
                "source": "split_seen_control_verification_only" if split == "control" else record["source"],
                "source_path": record["path"],
                "source_sha256": record["sha256"],
                "perceptual_hash": record["perceptual_hash"],
                "source_csv": record["source_csv"],
                "source_row": record["source_row"],
                "processing": record.get("reason", "copied_unchanged"),
            })


def _write_manifest(path: Path, root_name: str, records: list[dict[str, Any]]) -> dict[str, Any]:
    payload = {
        "schema_version": 1,
        "mode": "derived_map_dataset_root",
        "root": root_name,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "frames": [{
            "path": f"images/{record['sha256']}.png",
            "sha256": record["sha256"],
            "perceptual_hash": record["perceptual_hash"],
            "width": record["width"],
            "height": record["height"],
            "labels": record["labels"],
            "screen_id": record["screen_id"],
            "material_kind": record["material_kind"],
            "source_path": record["path"],
            "source_csv": record["source_csv"],
            "source_row": record["source_row"],
            "processing": record.get("reason", "copied_unchanged"),
        } for record in records],
    }
    target = _OutputTarget(path, _directory_identity(path.parent))
    _write_json(target, payload)
    return {"path": path.name, "sha256": _sha256(path.read_bytes()), "frames": len(records)}


def _write_root(
    project_root: Path,
    temporary_root: Path,
    final_root: Path,
    split: str,
    records: list[dict[str, Any]],
) -> dict[str, Any]:
    root_path = temporary_root / split
    images = root_path / "images"
    images.mkdir(parents=True)
    for record in records:
        target = images / f"{record['sha256']}.png"
        with target.open("xb") as handle:
            handle.write((project_root / record["path"]).read_bytes())
    _write_csv(root_path / "labels.csv", records, split)
    manifest = _write_manifest(root_path / "manifest.json", split, records)
    manifest["path"] = f"{split}/manifest.json"
    return {
        "root": (final_root / split).relative_to(project_root).as_posix(),
        "labels_csv": (final_root / split / "labels.csv").relative_to(project_root).as_posix(),
        "labels_csv_sha256": _sha256((root_path / "labels.csv").read_bytes()),
        "manifest": manifest,
        "frames": len(records),
    }


def materialize(
    *,
    root: str | Path,
    source_root: str,
    replay_root: str,
    split_manifest: str,
    round_id: str,
    out_root: str,
) -> tuple[Path, dict[str, Any]]:
    project_root = Path(root).resolve()
    source = _resolve(project_root, source_root)
    replay = _resolve(project_root, replay_root)
    output = _resolve(project_root, out_root)
    if output.is_relative_to(source) or output.is_relative_to(replay) or source.is_relative_to(output) or replay.is_relative_to(output):
        raise ValueError("输出根不得与源数据根互相包含")
    if os.path.lexists(output):
        raise FileExistsError(f"拒绝覆盖既有输出根：{output}")
    trust, split, _ = _load_split(project_root, "data/reports/objective_rounds.jsonl", round_id, split_manifest)
    split_frames = _validate_split_frames(project_root, split)
    source_before, source_files = _tree_digest(project_root, source)
    replay_before, replay_files = _tree_digest(project_root, replay)
    records = [*_enumerate_source(project_root, source_root), *_enumerate_source(project_root, replay_root)]
    classified = _classify(records, split_frames, int(split["near_duplicate_threshold"]))
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=f".{output.name}.tmp-", dir=output.parent))
    try:
        roots = {
            split_name: _write_root(project_root, temporary, output, split_name, classified["roots"][split_name])
            for split_name in ("train", "val", "control")
        }
        output_digest, _ = _tree_digest(project_root, temporary, exclude={"materialization_report.json"})
        report = {
            "schema_version": 1,
            "mode": "map_dataset_materialization_dry_run",
            "round_id": round_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "trust": {
                "ledger": trust["ledger"],
                "ledger_sha256": trust["ledger_sha256"],
                "split_manifest": trust["split_manifest"],
                "split_manifest_sha256": trust["split_manifest_sha256"],
            },
            "source_roots": {
                "source": {
                    "path": source.relative_to(project_root).as_posix(),
                    "tree_sha256_before": source_before,
                    "tree_sha256_after": source_before,
                    "files": source_files,
                },
                "replay": {
                    "path": replay.relative_to(project_root).as_posix(),
                    "tree_sha256_before": replay_before,
                    "tree_sha256_after": replay_before,
                    "files": replay_files,
                },
            },
            "output_root": output.relative_to(project_root).as_posix(),
            "output_tree_sha256": output_digest,
            "roots": roots,
            "counts": {
                "source_records": len(records),
                "train": len(classified["roots"]["train"]),
                "val": len(classified["roots"]["val"]),
                "control": len(classified["roots"]["control"]),
                "removed_train_aliases": len(classified["removed_train_aliases"]),
                "removed_duplicate_aliases": len(classified["removed_duplicate_aliases"]),
                "holdout_excluded": len(classified["holdout_excluded"]),
                "seen_control_near_duplicate_excluded": len(classified["seen_control_near_duplicate_excluded"]),
            },
            "cross_split_aliases_after": classified["cross_split_aliases_after"],
            "removed_train_aliases": classified["removed_train_aliases"],
            "removed_duplicate_aliases": classified["removed_duplicate_aliases"],
            "holdout_excluded": classified["holdout_excluded"],
            "seen_control_near_duplicate_excluded": classified["seen_control_near_duplicate_excluded"],
            "environment": {
                "python": sys.version,
                "platform": sys.platform,
                "game_versions": sorted({str(frame.get("game_version")) for frame in split_frames["train"] + split_frames["seen_control"] + split_frames["holdout"] if frame.get("game_version")}),
                "note": "Synthetic source CSV does not record per-frame DPI/HDR/window mode; unknown values remain null.",
            },
            "license": "project_internal",
            "privacy": "contains_game_screens",
            "upload_allowed": False,
            "safety": {
                "learning_first": True,
                "dry_run": True,
                "model_trained": False,
                "model_deployed": False,
                "game_window_connected": False,
                "input_controller_created": False,
                "keyboard_mouse_input_sent": False,
                "source_modified": False,
            },
            "command": [sys.executable, *sys.argv],
        }
        report_path = temporary / "materialization_report.json"
        target = _OutputTarget(report_path, _directory_identity(temporary))
        _write_json(target, report)
        source_after, _ = _tree_digest(project_root, source)
        replay_after, _ = _tree_digest(project_root, replay)
        if source_after != source_before or replay_after != replay_before:
            raise ValueError("物化期间源数据根发生变化")
        if os.path.lexists(output):
            raise FileExistsError(f"输出根在发布前已存在：{output}")
        os.rename(temporary, output)
        return output, report
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="物化 duplicate-safe map 数据集；不训练、不部署、不连接游戏")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--source-root", default="data/dataset")
    parser.add_argument("--replay-root", default="data/jsonl_finetune_prod")
    parser.add_argument("--split-manifest", default=DEFAULT_SPLIT)
    parser.add_argument("--round-id", default=DEFAULT_ROUND_ID)
    parser.add_argument("--out-root", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if not args.dry_run:
        parser.error("当前入口只支持 --dry-run（仅物化，不训练）")
    try:
        output, report = materialize(
            root=args.root,
            source_root=args.source_root,
            replay_root=args.replay_root,
            split_manifest=args.split_manifest,
            round_id=args.round_id,
            out_root=args.out_root,
        )
        print(json.dumps({
            "status": "materialized",
            "output_root": str(output),
            "counts": report["counts"],
            "cross_split_aliases_after": report["cross_split_aliases_after"],
            "source_unchanged": report["safety"]["source_modified"] is False,
            "report": str(output / "materialization_report.json"),
        }, ensure_ascii=False, indent=2))
        return 0
    except Exception:
        traceback.print_exc()
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
