"""只读审计候选复核清单的标签覆盖；不导入、不训练、不连接游戏。"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DEFAULT_LABELS = ("daily_reward", "mail", "sign_in")
REPORT_MODE = "read_only_candidate_label_coverage_audit"


def _record_labels(record: dict[str, Any]) -> set[str]:
    labels: set[str] = set()
    for key in ("proposed_label", "human_label", "screen_id"):
        value = record.get(key)
        if value:
            labels.add(str(value).strip())
    raw = record.get("labels")
    if isinstance(raw, list):
        labels.update(str(value).strip() for value in raw if str(value).strip())
    elif isinstance(raw, str):
        labels.update(value.strip() for value in raw.replace("|", ";").split(";") if value.strip())
    return labels


def _is_fixture(record: dict[str, Any]) -> bool:
    reviewer = str(record.get("reviewer") or "").strip().lower()
    note = str(record.get("review_note") or "").strip().lower()
    return (
        record.get("fixture") is True
        or reviewer == "test-reviewer"
        or "test-only" in note
        or "not user human confirmation" in note
    )


def _validate_frame(record: dict[str, Any]) -> dict[str, Any]:
    raw_path = record.get("frame_path") or record.get("path")
    if not raw_path:
        return {"valid": False, "reason": "missing_frame_path"}
    path = Path(str(raw_path)).expanduser()
    if not path.is_file():
        return {"valid": False, "reason": "missing_frame"}
    data = path.read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    expected = str(record.get("sha256") or "").lower()
    if expected and actual != expected:
        return {"valid": False, "reason": "sha256_mismatch"}
    image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        return {"valid": False, "reason": "decode_failed"}
    height, width = image.shape[:2]
    if width * 9 != height * 16:
        return {"valid": False, "reason": "invalid_aspect_ratio", "width": width, "height": height}
    return {"valid": True, "sha256": actual, "width": width, "height": height}


def audit_candidate_manifests(
    manifest_paths: Sequence[str | Path],
    labels: Sequence[str] = DEFAULT_LABELS,
) -> dict[str, Any]:
    requested = list(dict.fromkeys(labels))
    if not requested:
        raise ValueError("labels 不能为空")
    entries: dict[str, dict[str, Any]] = {}
    raw_counts: dict[str, Counter[str]] = {label: Counter() for label in requested}
    manifest_rows: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    for raw_manifest in manifest_paths:
        manifest = Path(raw_manifest)
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("records"), list):
                raise ValueError("manifest 必须包含 records 列表")
            records = data["records"]
        except Exception as exc:  # noqa: BLE001 - 坏 manifest 必须进入审计报告
            errors.append({"manifest": str(manifest), "error_type": type(exc).__name__, "error": str(exc)})
            continue
        relevant_raw = 0
        for index, record in enumerate(records):
            if not isinstance(record, dict):
                errors.append({"manifest": str(manifest), "index": index, "error": "record 不是对象"})
                continue
            record_labels = _record_labels(record)
            relevant = record_labels & set(requested)
            if not relevant:
                continue
            relevant_raw += 1
            digest = str(record.get("sha256") or "").lower()
            key = digest if re.fullmatch(r"[0-9a-f]{64}", digest) else f"{manifest}:{index}"
            entry = entries.setdefault(key, {"labels": set(), "records": []})
            entry["labels"].update(record_labels)
            entry["records"].append((manifest, index, record))
            for label in relevant:
                raw_counts[label]["records"] += 1
                raw_counts[label][f"review:{record.get('review_status') or 'unknown'}"] += 1
                raw_counts[label][f"candidate:{record.get('candidate_status') or 'unknown'}"] += 1
                if _is_fixture(record):
                    raw_counts[label]["fixture_records"] += 1
        manifest_rows.append({
            "manifest": str(manifest),
            "mode": data.get("mode"),
            "records": len(records),
            "relevant_raw_records": relevant_raw,
        })

    report_labels: dict[str, Any] = {}
    for label in requested:
        unique = [entry for entry in entries.values() if label in entry["labels"]]
        invalid: list[dict[str, Any]] = []
        valid_images = 0
        real_valid_images = 0
        for entry in unique:
            records = entry["records"]
            validations = [_validate_frame(record) for _, _, record in records]
            valid = next((item for item in validations if item["valid"]), None)
            conflict = len(entry["labels"]) > 1
            if valid is not None and not conflict:
                valid_images += 1
                if not all(_is_fixture(record) for _, _, record in records):
                    real_valid_images += 1
                continue
            manifest, index, _ = records[0]
            invalid.append({
                "manifest": str(manifest),
                "index": index,
                "sha256": records[0][2].get("sha256"),
                "reason": "cross_label_conflict" if conflict else validations[0]["reason"],
            })
        counts = raw_counts[label]
        report_labels[label] = {
            "raw_records": counts["records"],
            "unique_records": len(unique),
            "real_unique_records": sum(
                not all(_is_fixture(record) for _, _, record in entry["records"])
                for entry in unique
            ),
            "fixture_records": counts["fixture_records"],
            "valid_images": valid_images,
            "real_valid_images": real_valid_images,
            "review_status": {
                key.removeprefix("review:"): value
                for key, value in counts.items() if key.startswith("review:")
            },
            "candidate_status": {
                key.removeprefix("candidate:"): value
                for key, value in counts.items() if key.startswith("candidate:")
            },
            "invalid_records": invalid,
        }

    missing = [label for label in requested if report_labels[label]["real_valid_images"] == 0]
    return {
        "schema_version": 1,
        "mode": REPORT_MODE,
        "labels": report_labels,
        "manifests": manifest_rows,
        "manifest_errors": errors,
        "missing_labels": missing,
        "ok": not errors and not missing,
        "safety": {
            "game_window_connected": False,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
            "dataset_imported": False,
            "model_trained": False,
            "coverage_counted": False,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="只读审计候选复核清单的标签覆盖")
    parser.add_argument("--manifest", action="append", default=[], help="review manifest 路径，可重复")
    parser.add_argument("--labels", nargs="+", default=list(DEFAULT_LABELS), help="要审计的标签")
    parser.add_argument("--fail-on-missing", action="store_true", help="缺少真实有效候选时返回 1")
    args = parser.parse_args()
    manifests = args.manifest or sorted((ROOT / "data").rglob("review_manifest*.json"))
    report = audit_candidate_manifests(manifests, args.labels)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["manifest_errors"]:
        return 2
    return 1 if args.fail_on_missing and report["missing_labels"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
