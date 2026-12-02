"""Validate frozen map train/val/control consumption without training."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import stat
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.perception.uinet.dataset import UiDataset  # noqa: E402
from scripts.evaluate_new_model_probe import (  # noqa: E402
    _OutputTarget,
    _directory_identity,
    _resolve,
    _write_json,
)
from scripts.finetune_map_holdout import _reject_reparse_chain  # noqa: E402


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _model_labels(path: Path) -> list[str]:
    checkpoint = torch.load(path, map_location="cpu", weights_only=True)
    labels = checkpoint.get("labels") if isinstance(checkpoint, dict) else None
    if not isinstance(labels, list) or not labels or any(not isinstance(item, str) or not item for item in labels):
        raise ValueError("模型 checkpoint 缺少有效 labels 列表")
    if len(labels) != len(set(labels)):
        raise ValueError("模型 labels 存在重复")
    return labels


def _row_labels(row: dict[str, str]) -> list[str]:
    raw = row.get("labels") or row.get("label") or row.get("screen_id") or ""
    return sorted({item.strip() for item in str(raw).replace("|", ";").split(";") if item.strip()})


def _read_split(root: Path, split_root: Path, split: str) -> list[dict[str, Any]]:
    csv_path = _resolve(root, split_root / "labels.csv")
    _reject_reparse_chain(root, csv_path)
    if not csv_path.is_file():
        raise FileNotFoundError(f"缺少 split labels.csv：{csv_path}")
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise ValueError(f"split 没有记录：{split}")
    records: list[dict[str, Any]] = []
    seen_paths: set[Path] = set()
    for row_number, row in enumerate(rows, start=2):
        if str(row.get("split") or "").strip().lower() != split:
            raise ValueError(f"{csv_path}:{row_number} split 不是 {split}")
        filename = str(row.get("filename") or row.get("file") or "").strip()
        if not filename:
            raise ValueError(f"{csv_path}:{row_number} filename 为空")
        filename_path = Path(filename)
        if filename_path.is_absolute() or ".." in filename_path.parts:
            raise ValueError(f"{csv_path}:{row_number} filename 不得为绝对路径或包含上级组件")
        candidate = split_root / "images" / filename
        if not os.path.lexists(candidate):
            candidate = split_root / filename
        path = _resolve(root, candidate)
        if not path.is_relative_to(split_root):
            raise ValueError(f"{csv_path}:{row_number} filename 逃逸 split 根")
        if path.exists():
            _reject_reparse_chain(root, path)
            if not stat.S_ISREG(path.stat().st_mode):
                raise ValueError(f"{csv_path}:{row_number} 不是常规文件：{path}")
        if path in seen_paths:
            raise ValueError(f"{csv_path}:{row_number} 路径重复：{path}")
        seen_paths.add(path)
        labels = _row_labels(row)
        if not labels:
            raise ValueError(f"{csv_path}:{row_number} labels 为空")
        records.append({"path": path, "labels": labels, "row_number": row_number})
    return records


def _items(roots: list[Path], labels: list[str], split: str) -> tuple[UiDataset, dict[Path, set[str]]]:
    dataset = UiDataset(roots, labels, split=split, aug=None, use_export_split=True)
    return dataset, {path.resolve(): {labels[index] for index in indices} for path, indices in dataset.items}


def validate_map_training_input(
    *,
    root: str | Path,
    dataset_root: str,
    model: str,
    out_report: str,
) -> tuple[Path, dict[str, Any]]:
    project_root = Path(root).resolve()
    dataset = _resolve(project_root, dataset_root)
    model_path = _resolve(project_root, model)
    output = _resolve(project_root, out_report)
    if os.path.lexists(output):
        raise FileExistsError(f"拒绝覆盖既有输出：{output}")
    labels = _model_labels(model_path)
    label_set = set(labels)
    errors: list[str] = []
    report: dict[str, Any] = {
        "schema_version": 1,
        "mode": "frozen_map_training_input_preflight",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "dataset_root": dataset.relative_to(project_root).as_posix(),
        "model": model_path.relative_to(project_root).as_posix(),
        "model_sha256": _sha256(model_path),
        "model_labels": labels,
        "roots": {},
        "control_leakage": {},
        "errors": errors,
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
    records_by_split: dict[str, list[dict[str, Any]]] = {}
    split_roots: dict[str, Path] = {}
    for split in ("train", "val", "control"):
        split_root = _resolve(project_root, dataset / split)
        _reject_reparse_chain(project_root, split_root)
        split_roots[split] = split_root
        records = _read_split(project_root, split_root, split)
        records_by_split[split] = records
        expected = {record["path"] for record in records}
        dataset_obj, actual_map = _items([split_root], labels, split)
        actual = set(actual_map)
        missing = sorted(expected - actual)
        unexpected = sorted(actual - expected)
        outside_rows = [
            {
                "path": record["path"].relative_to(project_root).as_posix(),
                "row_number": record["row_number"],
                "labels": record["labels"],
                "outside_model_labels": sorted(set(record["labels"]) - label_set),
            }
            for record in records
            if set(record["labels"]) - label_set
        ]
        no_model_rows = [record for record in records if not set(record["labels"]) & label_set]
        report["roots"][split] = {
            "csv_rows": len(records),
            "dataset_items": len(dataset_obj),
            "missing_paths": [path.relative_to(project_root).as_posix() for path in missing],
            "unexpected_paths": [path.relative_to(project_root).as_posix() for path in unexpected],
            "outside_model_labels": sorted({label for record in records for label in record["labels"]} - label_set),
            "rows_with_outside_labels": outside_rows,
            "rows_with_no_model_labels": len(no_model_rows),
        }
        if missing or unexpected:
            errors.append(f"{split} 路径集合与 UiDataset 不一致：missing={len(missing)} unexpected={len(unexpected)}")
        if outside_rows:
            errors.append(f"{split} 存在模型标签覆盖缺口：{len(outside_rows)} 行")

    for split in ("train", "val"):
        roots = [split_roots[split], split_roots["control"]]
        _, actual_map = _items(roots, labels, split)
        control_paths = {record["path"] for record in records_by_split["control"]}
        leakage = sorted(control_paths & set(actual_map))
        report["control_leakage"][split] = [path.relative_to(project_root).as_posix() for path in leakage]
        if leakage:
            errors.append(f"control 泄漏进入 {split}：{len(leakage)}")

    train_paths = {record["path"] for record in records_by_split["train"]}
    val_paths = {record["path"] for record in records_by_split["val"]}
    control_paths = {record["path"] for record in records_by_split["control"]}
    if train_paths & val_paths or train_paths & control_paths or val_paths & control_paths:
        errors.append("train/val/control 路径集合存在交集")

    report["status"] = "passed" if not errors else "failed"
    report["command"] = [sys.executable, *sys.argv]
    output.parent.mkdir(parents=True, exist_ok=True)
    _reject_reparse_chain(project_root, output.parent)
    target = _OutputTarget(output, _directory_identity(output.parent))
    _write_json(target, report)
    return output, report


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="校验 final2 冻结 split 消费；不训练、不部署、不连接游戏")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--dataset-root", required=True)
    parser.add_argument("--model", default="assets/models/uinet.pt")
    parser.add_argument("--out-report", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if not args.dry_run:
        parser.error("当前入口只支持 --dry-run")
    try:
        output, report = validate_map_training_input(
            root=args.root,
            dataset_root=args.dataset_root,
            model=args.model,
            out_report=args.out_report,
        )
        print(json.dumps({
            "status": report["status"],
            "report": str(output),
            "roots": {name: {"csv_rows": item["csv_rows"], "dataset_items": item["dataset_items"], "outside_model_labels": item["outside_model_labels"]} for name, item in report["roots"].items()},
            "errors": report["errors"],
        }, ensure_ascii=False, indent=2))
        return 0 if report["status"] == "passed" else 2
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
