"""Build a ledger-bound map training plan without training or connecting to the game."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import stat
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.perception.image_hash import perceptual_hash  # noqa: E402
from scripts.evaluate_new_model_probe import (  # noqa: E402
    REAL_SOURCE_KINDS,
    _OutputTarget,
    _directory_identity,
    _ledger_artifact,
    _load_ledger_record,
    _resolve,
    _write_json,
    load_trust_context,
)

DEFAULT_ROUND_ID = "objective_025_map_blind_baseline"
DEFAULT_SPLIT = "data/reports/objective_rounds/objective_025_map_blind_baseline/split_manifest.json"
DEFAULT_DATA_ROOTS = ("data/dataset", "data/jsonl_finetune_prod")
LABEL_PATTERN = re.compile(r"[A-Za-z0-9_-]+")
SHA_PATTERN = re.compile(r"[0-9a-f]{64}")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hamming(left: int, right: int) -> int:
    return int(left ^ right).bit_count()


def _reject_reparse_chain(root: Path, path: Path) -> None:
    relative = path.relative_to(root)
    current = root
    for part in relative.parts:
        current = current / part
        info = os.lstat(current)
        attributes = getattr(info, "st_file_attributes", 0)
        if attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
            raise ValueError(f"路径链包含 reparse point：{current}")
        if current != path and not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"路径链包含非目录：{current}")


def _inspect_image(root: Path, path: Path) -> dict[str, Any]:
    _reject_reparse_chain(root, path)
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size == 0:
        raise ValueError(f"不是唯一普通文件：{path}")
    data = path.read_bytes()
    image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.ndim != 3 or image.shape[2] < 3 or image.size == 0:
        raise ValueError(f"图像无法解码：{path}")
    image_hash = perceptual_hash(image)
    if image_hash is None:
        raise ValueError(f"图像 pHash 无法计算：{path}")
    height, width = image.shape[:2]
    return {
        "path": path.relative_to(root).as_posix(),
        "sha256": _sha256(data),
        "perceptual_hash": int(image_hash),
        "width": int(width),
        "height": int(height),
    }


def _load_split(
    root: Path,
    ledger_path: str,
    round_id: str,
    split_manifest: str,
) -> tuple[dict[str, Any], dict[str, Any], Path]:
    trust = load_trust_context(
        root=root,
        ledger_path=ledger_path,
        round_id=round_id,
        trust_artifact=split_manifest,
    )
    record, ledger_hash = _load_ledger_record(root, ledger_path, round_id)
    if ledger_hash != trust["ledger_sha256"]:
        raise ValueError("账本在信任上下文读取期间发生变化")
    split_path, split_bytes = _ledger_artifact(root, record, split_manifest)
    if _sha256(split_bytes) != trust["split_manifest_sha256"]:
        raise ValueError("split manifest 在信任上下文读取期间发生变化")
    payload = json.loads(split_bytes.decode("utf-8"))
    if payload.get("schema_version") != 1 or payload.get("round_id") != round_id:
        raise ValueError("split manifest schema/round_id 不匹配")
    if payload.get("target") != "map":
        raise ValueError("split manifest target 必须是 map")
    threshold = payload.get("near_duplicate_threshold")
    if type(threshold) is not int or not 0 <= threshold <= 64:
        raise ValueError("near_duplicate_threshold 必须是 0..64 的整数")
    if payload.get("holdout_excluded_from_training_roots") is not True:
        raise ValueError("split manifest 未声明 holdout 排除")
    safety = payload.get("safety")
    if not isinstance(safety, dict) or safety.get("learning_first") is not True:
        raise ValueError("split manifest 缺少 learning-first 安全声明")
    for field in ("game_window_connected", "input_controller_created", "keyboard_mouse_input_sent"):
        if safety.get(field) is not False:
            raise ValueError(f"split manifest 安全字段非法：{field}")
    for key in ("train", "seen_control", "holdout"):
        if not isinstance(payload.get(key), list) or not payload[key]:
            raise ValueError(f"split manifest.{key} 必须是非空列表")
    baseline = payload.get("production_baseline")
    if not isinstance(baseline, dict):
        raise ValueError("split manifest.production_baseline 必须是对象")
    for key, expected in (
        ("model", trust.get("model")),
        ("ood", trust.get("ood")),
        ("model_sha256", trust.get("expected_model_sha256")),
        ("ood_sha256", trust.get("expected_ood_sha256")),
    ):
        if baseline.get(key) != expected:
            raise ValueError(f"production_baseline.{key} 与信任上下文不一致")
    return trust, payload, split_path


def _validate_split_frames(root: Path, payload: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    threshold = int(payload["near_duplicate_threshold"])
    result: dict[str, list[dict[str, Any]]] = {}
    for key in ("train", "seen_control", "holdout"):
        frames: list[dict[str, Any]] = []
        for entry in payload[key]:
            if not isinstance(entry, dict):
                raise ValueError(f"split manifest.{key} 条目必须是对象")
            label = str(entry.get("label") or "")
            source_kind = str(entry.get("source_kind") or "")
            if LABEL_PATTERN.fullmatch(label) is None or source_kind not in REAL_SOURCE_KINDS:
                raise ValueError(f"split manifest.{key} label/source_kind 非法")
            if SHA_PATTERN.fullmatch(str(entry.get("sha256") or "")) is None:
                raise ValueError(f"split manifest.{key} sha256 非法")
            path = _resolve(root, str(entry.get("path") or ""))
            inspected = _inspect_image(root, path)
            if inspected["sha256"] != entry["sha256"]:
                raise ValueError(f"split manifest.{key} SHA-256 不符：{path}")
            if inspected["perceptual_hash"] != entry.get("perceptual_hash"):
                raise ValueError(f"split manifest.{key} pHash 不符：{path}")
            if inspected["width"] != entry.get("width") or inspected["height"] != entry.get("height"):
                raise ValueError(f"split manifest.{key} 尺寸不符：{path}")
            frames.append({**entry, **inspected})
        result[key] = frames
    all_frames = [frame for key in ("train", "seen_control", "holdout") for frame in result[key]]
    paths = [frame["path"] for frame in all_frames]
    hashes = [frame["sha256"] for frame in all_frames]
    if len(paths) != len(set(paths)) or len(hashes) != len(set(hashes)):
        raise ValueError("split manifest 存在跨集合重复路径或 SHA-256")
    for index, left in enumerate(all_frames):
        for right in all_frames[index + 1:]:
            if _hamming(left["perceptual_hash"], right["perceptual_hash"]) <= threshold:
                raise ValueError(
                    "split manifest 存在跨集合 pHash 近重复："
                    f"{left['path']} vs {right['path']}"
                )
    live = result["train"] + result["seen_control"]
    expected_pairwise = payload.get("live_pairwise_hamming")
    if not isinstance(expected_pairwise, list) or len(expected_pairwise) != len(live):
        raise ValueError("live_pairwise_hamming 维度不符")
    for left_index, left in enumerate(live):
        row = expected_pairwise[left_index]
        if not isinstance(row, list) or len(row) != len(live):
            raise ValueError("live_pairwise_hamming 维度不符")
        for right_index, right in enumerate(live):
            if row[right_index] != _hamming(left["perceptual_hash"], right["perceptual_hash"]):
                raise ValueError("live_pairwise_hamming 与实测值不一致")
    expected_holdout = payload.get("holdout_to_live_hamming")
    if not isinstance(expected_holdout, list) or len(expected_holdout) != len(live):
        raise ValueError("holdout_to_live_hamming 维度不符")
    for frame, expected in zip(live, expected_holdout, strict=True):
        for holdout in result["holdout"]:
            if expected != _hamming(frame["perceptual_hash"], holdout["perceptual_hash"]):
                raise ValueError("holdout_to_live_hamming 与实测值不一致")
    return result


def _verify_production_artifacts(root: Path, trust: dict[str, Any]) -> None:
    for key, hash_key in (("model", "expected_model_sha256"), ("ood", "expected_ood_sha256")):
        path = _resolve(root, str(trust.get(key) or ""))
        _reject_reparse_chain(root, path)
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size == 0:
            raise ValueError(f"生产工件不是唯一普通文件：{path}")
        if _sha256(path.read_bytes()) != trust.get(hash_key):
            raise ValueError(f"生产工件 SHA-256 不符：{path}")


def _parse_labels(row: dict[str, str], source: Path, row_number: int) -> list[str]:
    raw = row.get("labels") or row.get("label") or row.get("screen_id") or ""
    names = [item.strip() for item in str(raw).replace("|", ";").split(";") if item.strip()]
    if not names or any(LABEL_PATTERN.fullmatch(name) is None for name in names):
        raise ValueError(f"{source}:{row_number} labels 非法")
    return sorted(set(names))


def _enumerate_records(
    root: Path,
    data_roots: Sequence[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    records: list[dict[str, Any]] = []
    excluded_duplicates: list[dict[str, Any]] = []
    excluded_validation: list[dict[str, Any]] = []
    control_records: list[dict[str, Any]] = []
    seen_paths: dict[str, str] = {}
    train_hashes: dict[str, dict[str, Any]] = {}
    validation_hashes: dict[str, dict[str, Any]] = {}
    control_hashes: dict[str, dict[str, Any]] = {}
    cross_split_aliases: set[tuple[str, str]] = set()
    control_overlaps: set[tuple[str, str]] = set()
    for raw_root in data_roots:
        data_root = _resolve(root, raw_root)
        _reject_reparse_chain(root, data_root)
        csv_path = data_root / "labels.csv"
        if not csv_path.is_file():
            raise FileNotFoundError(f"训练根缺少 labels.csv：{data_root}")
        _reject_reparse_chain(root, csv_path)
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
                if csv_split not in {"train", "val", "control"}:
                    raise ValueError(f"{csv_path}:{row_number} split 必须是 train、val 或 control")
                candidate = data_root / "images" / filename
                if not candidate.exists():
                    candidate = data_root / filename
                path = _resolve(root, candidate)
                if not path.is_relative_to(data_root):
                    raise ValueError(f"{csv_path}:{row_number} filename 逃逸源数据根")
                inspected = _inspect_image(root, path)
                labels = _parse_labels(row, csv_path, row_number)
                if inspected["path"] in seen_paths:
                    raise ValueError(
                        f"训练记录路径重复：{inspected['path']} 与 {seen_paths[inspected['path']]}"
                    )
                seen_paths[inspected["path"]] = csv_path.relative_to(root).as_posix()
                record = {
                    **inspected,
                    "labels": labels,
                    "screen_id": str(row.get("screen_id") or labels[0]),
                    "csv_split": csv_split,
                    "source_root": data_root.relative_to(root).as_posix(),
                    "source_csv": csv_path.relative_to(root).as_posix(),
                    "row_number": row_number,
                }
                if csv_split == "control":
                    previous = control_hashes.get(inspected["sha256"])
                    if previous is not None:
                        raise ValueError(f"control 记录 SHA-256 重复：{inspected['path']} 与 {previous['path']}")
                    control_hashes[inspected["sha256"]] = record
                    control_records.append(record)
                    continue
                if csv_split == "val":
                    previous = validation_hashes.get(inspected["sha256"])
                    if previous is not None and previous["labels"] != labels:
                        raise ValueError(
                            f"验证记录 SHA-256 别名标签冲突：{inspected['path']} 与 {previous['path']}"
                        )
                    validation_hashes.setdefault(inspected["sha256"], record)
                    excluded_validation.append({**record, "reason": "csv_split_val"})
                    continue
                previous = train_hashes.get(inspected["sha256"])
                if previous is not None:
                    if previous["labels"] != labels:
                        raise ValueError(
                            f"训练记录 SHA-256 别名标签冲突：{inspected['path']} 与 {previous['path']}"
                        )
                    excluded_duplicates.append({
                        **record,
                        "reason": "duplicate_sha_alias",
                        "canonical_path": previous["path"],
                    })
                    continue
                train_hashes[inspected["sha256"]] = record
                records.append(record)
    for digest, train_record in train_hashes.items():
        validation_record = validation_hashes.get(digest)
        if validation_record is not None:
            cross_split_aliases.add((train_record["path"], validation_record["path"]))
    if cross_split_aliases:
        raise ValueError(f"训练/验证存在跨 split SHA-256 别名：{sorted(cross_split_aliases)}")
    for digest, control_record in control_hashes.items():
        for other in (train_hashes.get(digest), validation_hashes.get(digest)):
            if other is not None:
                control_overlaps.add((control_record["path"], other["path"]))
    if control_overlaps:
        raise ValueError(f"control 与 train/val 存在 SHA-256 重叠：{sorted(control_overlaps)}")
    if not records:
        raise ValueError("训练根没有可枚举记录")
    return records, excluded_duplicates, excluded_validation, control_records


def _build_plan(
    root: Path,
    trust: dict[str, Any],
    split: dict[str, Any],
    split_frames: dict[str, list[dict[str, Any]]],
    data_roots: Sequence[str],
) -> dict[str, Any]:
    records, excluded_duplicates, excluded_validation, control_records = _enumerate_records(root, data_roots)
    threshold = int(split["near_duplicate_threshold"])
    holdout = split_frames["holdout"]
    seen_control = split_frames["seen_control"]
    split_train = split_frames["train"]
    holdout_paths = {frame["path"] for frame in holdout}
    holdout_hashes = {frame["sha256"] for frame in holdout}
    seen_paths = {frame["path"] for frame in seen_control}
    seen_hashes = {frame["sha256"] for frame in seen_control}
    train_hashes = {frame["sha256"] for frame in split_train}
    train: list[dict[str, Any]] = []
    excluded_seen_control: list[dict[str, Any]] = []
    observed_split_train: set[str] = set()
    observed_seen_control: set[str] = set()
    for record in control_records:
        expected = next(
            (
                frame for frame in seen_control
                if frame["sha256"] == record["sha256"] or frame["path"] == record["path"]
            ),
            None,
        )
        if expected is None or expected["label"] not in record["labels"]:
            raise ValueError(f"control 记录不是预声明 seen-control：{record['path']}")
        observed_seen_control.add(record["sha256"])
        excluded_seen_control.append({**record, "reason": "split_control_verification_only"})
    for record in records:
        holdout_distance = min(_hamming(record["perceptual_hash"], frame["perceptual_hash"]) for frame in holdout)
        if record["path"] in holdout_paths or record["sha256"] in holdout_hashes:
            raise ValueError(f"训练记录泄漏 holdout 路径或 SHA-256：{record['path']}")
        if holdout_distance <= threshold:
            raise ValueError(
                f"训练记录与 holdout pHash 距离 {holdout_distance} <= {threshold}：{record['path']}"
            )
        if record["sha256"] in train_hashes:
            expected = next(frame for frame in split_train if frame["sha256"] == record["sha256"])
            if expected["label"] not in record["labels"]:
                raise ValueError(f"预声明训练帧标签不一致：{record['path']}")
            observed_split_train.add(record["sha256"])
        if record["path"] in seen_paths or record["sha256"] in seen_hashes:
            expected = next(
                frame for frame in seen_control
                if frame["sha256"] == record["sha256"] or frame["path"] == record["path"]
            )
            if expected["label"] not in record["labels"]:
                raise ValueError(f"seen-control 帧标签不一致：{record['path']}")
            observed_seen_control.add(record["sha256"])
            excluded_seen_control.append({**record, "reason": "split_seen_control"})
            continue
        seen_distance = min(
            _hamming(record["perceptual_hash"], frame["perceptual_hash"]) for frame in seen_control
        )
        if seen_distance <= threshold:
            raise ValueError(
                f"训练记录与 seen-control pHash 距离 {seen_distance} <= {threshold}：{record['path']}"
            )
        train.append({
            **record,
            "min_holdout_hamming": holdout_distance,
            "min_seen_control_hamming": seen_distance,
        })
    missing_train = sorted(train_hashes - observed_split_train)
    missing_seen = sorted(seen_hashes - observed_seen_control)
    if missing_train:
        raise ValueError(f"训练根缺少预声明 train 帧：{missing_train}")
    if missing_seen:
        raise ValueError(f"训练根缺少预声明 seen-control 帧：{missing_seen}")
    if not train:
        raise ValueError("过滤后训练计划为空")
    return {
        "schema_version": 1,
        "mode": "map_holdout_training_plan_dry_run",
        "round_id": trust["round_id"],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "trust": {
            "ledger": trust["ledger"],
            "ledger_sha256": trust["ledger_sha256"],
            "split_manifest": trust["split_manifest"],
            "split_manifest_sha256": trust["split_manifest_sha256"],
            "model": trust["model"],
            "model_sha256": trust["expected_model_sha256"],
            "ood": trust["ood"],
            "ood_sha256": trust["expected_ood_sha256"],
        },
        "data_roots": list(data_roots),
        "near_duplicate_threshold": threshold,
        "counts": {
            "records_enumerated": len(records) + len(excluded_duplicates) + len(excluded_validation) + len(control_records),
            "train": len(train),
            "excluded_seen_control": len(excluded_seen_control),
            "excluded_control": len(control_records),
            "excluded_duplicate_sha": len(excluded_duplicates),
            "excluded_validation": len(excluded_validation),
            "holdout": len(holdout),
            "split_train": len(split_train),
            "split_seen_control": len(seen_control),
        },
        "holdout_leakage": False,
        "train": train,
        "excluded_seen_control": excluded_seen_control,
        "control": control_records,
        "excluded_duplicates": excluded_duplicates,
        "excluded_validation": excluded_validation,
        "holdout": holdout,
        "safety": {
            "learning_first": True,
            "dry_run": True,
            "model_trained": False,
            "model_deployed": False,
            "game_window_connected": False,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
        },
    }


def _validate_output(root: Path, value: str, protected_paths: Sequence[str]) -> _OutputTarget:
    output = _resolve(root, value)
    if output.suffix.lower() != ".json":
        raise ValueError("训练计划输出必须是 .json")
    protected = {_resolve(root, item) for item in protected_paths if item}
    if output in protected:
        raise ValueError(f"拒绝覆盖信任输入：{output}")
    if os.path.lexists(output):
        raise FileExistsError(f"拒绝覆盖既有输出：{output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    _reject_reparse_chain(root, output.parent)
    return _OutputTarget(output, _directory_identity(output.parent))


def build_plan(
    *,
    root: str | Path,
    ledger_path: str,
    round_id: str,
    split_manifest: str,
    data_roots: Sequence[str],
    out_plan: str,
) -> tuple[Path, dict[str, Any]]:
    root_path = Path(root).resolve()
    trust, split, split_path = _load_split(root_path, ledger_path, round_id, split_manifest)
    split_frames = _validate_split_frames(root_path, split)
    _verify_production_artifacts(root_path, trust)
    plan = _build_plan(root_path, trust, split, split_frames, data_roots)
    protected = [
        ledger_path,
        *trust.get("protected_paths", []),
        trust["split_manifest"],
        trust["model"],
        trust["ood"],
        *[frame["path"] for frames in split_frames.values() for frame in frames],
        *[frame.get("source_manifest") for frame in split_frames["holdout"] if frame.get("source_manifest")],
        *[record["source_csv"] for record in plan["train"]],
        *[record["path"] for record in plan["train"]],
        *[record["path"] for record in plan["excluded_seen_control"]],
        *[record["path"] for record in plan["excluded_duplicates"]],
        *[record["path"] for record in plan["excluded_validation"]],
    ]
    target = _validate_output(root_path, out_plan, protected)
    plan["command"] = [sys.executable, *sys.argv]
    _write_json(target, plan)
    return target.path, plan


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="生成 map 盲帧隔离训练计划；不训练、不部署、不连接游戏")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--ledger", default="data/reports/objective_rounds.jsonl")
    parser.add_argument("--round-id", default=DEFAULT_ROUND_ID)
    parser.add_argument("--split-manifest", default=DEFAULT_SPLIT)
    parser.add_argument("--data-root", action="append", default=None)
    parser.add_argument("--out-plan", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if not args.dry_run:
        parser.error("当前入口只支持 --dry-run")
    data_roots = args.data_root or list(DEFAULT_DATA_ROOTS)
    try:
        output, plan = build_plan(
            root=args.root,
            ledger_path=args.ledger,
            round_id=args.round_id,
            split_manifest=args.split_manifest,
            data_roots=data_roots,
            out_plan=args.out_plan,
        )
        print(json.dumps({
            "status": "dry_run_passed",
            "plan": str(output),
            "counts": plan["counts"],
            "holdout_leakage": plan["holdout_leakage"],
            "trust_sha256": plan["trust"]["split_manifest_sha256"],
        }, ensure_ascii=False, indent=2))
        return 0
    except Exception:
        traceback.print_exc()
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
