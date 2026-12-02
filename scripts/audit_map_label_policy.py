"""Audit map label coverage gaps without applying a label policy."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
import traceback
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.perception.image_hash import perceptual_hash  # noqa: E402
from scripts.evaluate_new_model_probe import (  # noqa: E402
    _OutputTarget,
    _directory_identity,
    _resolve,
    _write_json,
)
from scripts.finetune_map_holdout import _reject_reparse_chain  # noqa: E402
from scripts.validate_map_training_input import _model_labels, _read_split  # noqa: E402

POLICY_CANDIDATES: dict[str, list[dict[str, str]]] = {
    "loading": [
        {
            "action": "map_to",
            "target": "unknown",
            "rationale": "loading 是短暂过渡态，映射到 unknown 可避免模型把过渡帧当稳定界面。",
            "risk": "可能扩大 unknown 分布，影响开集拒识校准。",
        },
        {
            "action": "add_class",
            "rationale": "若加载界面需要独立识别与等待策略，可新增 loading 类。",
            "risk": "类别样本可能高度相似，训练与验证需按 pHash 独立组隔离。",
        },
    ],
    "login": [
        {
            "action": "add_class",
            "rationale": "login 是独立真实目标且当前模型完全缺失，新增类别可直接支持登录场景识别。",
            "risk": "需要足够独立组与真实评测，不能只用近重复帧凑数。",
        },
        {
            "action": "map_to",
            "target": "main_menu",
            "rationale": "仅当产品定义登录页属于主菜单入口时才考虑映射。",
            "risk": "登录页与主菜单语义不同，错误映射会污染 main_menu。",
        },
    ],
    "story_complete": [
        {
            "action": "add_class",
            "rationale": "story_complete 具有独立完成/继续语义，新增类别可避免被静默丢弃。",
            "risk": "可能与 dialog/main_menu 视觉接近，需要混淆矩阵与 OOD 复评。",
        },
        {
            "action": "map_to",
            "target": "dialog",
            "rationale": "若剧情完成页实际复用对话控件，可显式映射到 dialog。",
            "risk": "完成页与普通对话操作语义不同，映射会改变对话策略。",
        },
    ],
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _hamming(left: int, right: int) -> int:
    return int(left ^ right).bit_count()


def _preflight_outside_count(split: str, value: Any, errors: list[str]) -> int | None:
    if isinstance(value, list):
        return len(value)
    if type(value) is int and value >= 0:
        return value
    errors.append(f"{split} rows_with_outside_labels 必须是列表或非负整数")
    return None


def _groups(frames: list[dict[str, Any]], threshold: int) -> list[list[dict[str, Any]]]:
    parent = list(range(len(frames)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        left_root = find(left)
        right_root = find(right)
        if left_root != right_root:
            parent[right_root] = left_root

    for left in range(len(frames)):
        for right in range(left + 1, len(frames)):
            if _hamming(frames[left]["perceptual_hash"], frames[right]["perceptual_hash"]) <= threshold:
                union(left, right)
    grouped: dict[int, list[dict[str, Any]]] = {}
    for index, frame in enumerate(frames):
        grouped.setdefault(find(index), []).append(frame)
    return sorted(grouped.values(), key=lambda items: (-len(items), items[0]["path"]))


def _frame_record(project_root: Path, path: Path, labels: list[str], split: str, row: dict[str, str], row_number: int) -> dict[str, Any]:
    data = path.read_bytes()
    image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"图像无法解码：{path}")
    image_hash = perceptual_hash(image)
    if image_hash is None:
        raise ValueError(f"pHash 无法计算：{path}")
    return {
        "path": path.relative_to(project_root).as_posix(),
        "sha256": hashlib.sha256(data).hexdigest(),
        "perceptual_hash": int(image_hash),
        "width": int(image.shape[1]),
        "height": int(image.shape[0]),
        "labels": labels,
        "split": split,
        "source": str(row.get("source") or "unknown"),
        "screen_id": str(row.get("screen_id") or labels[0]),
        "row_number": row_number,
    }


def audit_label_policy(
    *,
    root: str | Path,
    dataset_root: str,
    model: str,
    preflight_report: str,
    out_policy: str,
    near_duplicate_threshold: int = 5,
) -> tuple[Path, dict[str, Any]]:
    project_root = Path(root).resolve()
    dataset = _resolve(project_root, dataset_root)
    model_path = _resolve(project_root, model)
    preflight_path = _resolve(project_root, preflight_report)
    output = _resolve(project_root, out_policy)
    if os.path.lexists(output):
        raise FileExistsError(f"拒绝覆盖既有输出：{output}")
    if not 0 <= near_duplicate_threshold <= 64:
        raise ValueError("near_duplicate_threshold 必须是 0..64 的整数")
    labels = _model_labels(model_path)
    model_label_set = set(labels)
    preflight = json.loads(preflight_path.read_text(encoding="utf-8"))
    errors: list[str] = []
    audit: dict[str, Any] = {
        "schema_version": 1,
        "mode": "map_label_policy_audit",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "dataset_root": dataset.relative_to(project_root).as_posix(),
        "model": model_path.relative_to(project_root).as_posix(),
        "model_sha256": _sha256(model_path),
        "model_labels": labels,
        "preflight_report": preflight_path.relative_to(project_root).as_posix(),
        "preflight_report_sha256": _sha256(preflight_path),
        "near_duplicate_threshold": near_duplicate_threshold,
        "labels": {},
        "errors": errors,
        "policy_status": "pending_user_confirmation",
        "policy_applied": False,
        "user_confirmation_required": True,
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
    frames_by_label: dict[str, list[dict[str, Any]]] = {}
    for split in ("train", "val", "control"):
        split_root = _resolve(project_root, dataset / split)
        _reject_reparse_chain(project_root, split_root)
        records = _read_split(project_root, split_root, split)
        csv_path = split_root / "labels.csv"
        with csv_path.open("r", encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        if len(rows) != len(records):
            raise ValueError(f"{split} CSV 行数与校验记录不一致")
        outside_rows = 0
        outside_labels: set[str] = set()
        for record, row in zip(records, rows, strict=True):
            outside = sorted(set(record["labels"]) - model_label_set)
            if not outside:
                continue
            outside_rows += 1
            outside_labels.update(outside)
            frame = _frame_record(project_root, record["path"], record["labels"], split, row, record["row_number"])
            for label in outside:
                frames_by_label.setdefault(label, []).append(frame)
        expected_root = preflight.get("roots", {}).get(split, {})
        expected_outside = expected_root.get("rows_with_outside_labels")
        expected_outside_count = _preflight_outside_count(split, expected_outside, errors)
        if expected_outside_count is not None and outside_rows != expected_outside_count:
            errors.append(
                f"{split} 缺口行数与 preflight 不一致：{outside_rows} != {expected_outside_count}"
            )
        if outside_labels != set(expected_root.get("outside_model_labels", [])):
            errors.append(f"{split} 缺口标签与 preflight 不一致：{sorted(outside_labels)}")

    for label in sorted(frames_by_label):
        frames = sorted(frames_by_label[label], key=lambda item: item["path"])
        groups = _groups(frames, near_duplicate_threshold)
        audit["labels"][label] = {
            "frame_count": len(frames),
            "split_counts": dict(Counter(frame["split"] for frame in frames)),
            "source_counts": dict(Counter(frame["source"] for frame in frames)),
            "screen_id_counts": dict(Counter(frame["screen_id"] for frame in frames)),
            "label_combination_counts": {
                ";".join(combination): count
                for combination, count in Counter(tuple(frame["labels"]) for frame in frames).items()
            },
            "independent_group_count": len(groups),
            "independent_groups": [
                {
                    "frame_count": len(group),
                    "frames": [
                        {
                            "path": frame["path"],
                            "sha256": frame["sha256"],
                            "perceptual_hash": frame["perceptual_hash"],
                            "split": frame["split"],
                        }
                        for frame in group
                    ],
                }
                for group in groups
            ],
            "representative_frames": [
                {
                    "path": frame["path"],
                    "sha256": frame["sha256"],
                    "perceptual_hash": frame["perceptual_hash"],
                    "split": frame["split"],
                    "source": frame["source"],
                    "screen_id": frame["screen_id"],
                    "labels": frame["labels"],
                }
                for frame in frames[:5]
            ],
            "policy_candidates": POLICY_CANDIDATES.get(label, [{
                "action": "add_class",
                "rationale": "模型缺失该标签；需先确认语义与独立组数量。",
                "risk": "未确认语义前不得自动新增或映射。",
            }]),
        }
    audit["audit_status"] = "passed" if not errors else "failed"
    audit["command"] = [sys.executable, *sys.argv]
    output.parent.mkdir(parents=True, exist_ok=True)
    _reject_reparse_chain(project_root, output.parent)
    target = _OutputTarget(output, _directory_identity(output.parent))
    _write_json(target, audit)
    return output, audit


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="审计 map 标签缺口；不训练、不部署、不应用政策")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--dataset-root", required=True)
    parser.add_argument("--model", default="assets/models/uinet.pt")
    parser.add_argument(
        "--preflight-report",
        default="data/reports/objective_rounds/objective_030_map_training_input_preflight/preflight_real_fix.json",
    )
    parser.add_argument("--out-policy", required=True)
    parser.add_argument("--near-duplicate-threshold", type=int, default=5)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if not args.dry_run:
        parser.error("当前入口只支持 --dry-run")
    try:
        output, report = audit_label_policy(
            root=args.root,
            dataset_root=args.dataset_root,
            model=args.model,
            preflight_report=args.preflight_report,
            out_policy=args.out_policy,
            near_duplicate_threshold=args.near_duplicate_threshold,
        )
        print(json.dumps({
            "status": report["audit_status"],
            "policy_status": report["policy_status"],
            "report": str(output),
            "labels": {
                name: {
                    "frame_count": item["frame_count"],
                    "split_counts": item["split_counts"],
                    "independent_group_count": item["independent_group_count"],
                }
                for name, item in report["labels"].items()
            },
            "errors": report["errors"],
        }, ensure_ascii=False, indent=2))
        return 0 if report["audit_status"] == "passed" else 2
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
