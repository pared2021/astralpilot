"""按非战斗采集清单审计真实语料覆盖；只读 manifest 和图片，不连接游戏。"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import traceback
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.config import resolve  # noqa: E402
from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.perception.image_hash import perceptual_hash  # noqa: E402
from scripts import capture_real_checklist, capture_real_frame  # noqa: E402

DEFAULT_CHECKLIST = capture_real_checklist.DEFAULT_CHECKLIST
REAL_SOURCE_KINDS = {"window_capture", "offline_image"}


def discover_manifests(inputs: list[str | Path]) -> list[Path]:
    manifests: set[Path] = set()
    for item in inputs:
        path = resolve(item)
        if path.is_file():
            manifests.add(path)
        elif path.is_dir():
            manifest = path / capture_real_frame.MANIFEST_NAME
            if not manifest.is_file():
                raise FileNotFoundError(f"目录中没有 manifest.json: {path}")
            manifests.add(manifest.resolve())
        else:
            raise FileNotFoundError(f"输入路径不存在: {path}")
    if not manifests:
        raise ValueError("至少需要一个 manifest 文件或语料目录")
    return sorted(manifests)


def _record_path(record: dict[str, Any], manifest_path: Path) -> Path:
    raw = Path(str(record.get("path", "")))
    if not raw.is_absolute():
        raw = manifest_path.parent / raw
    return raw.resolve()


def _independent_group_sizes(
    records: list[dict[str, Any]],
    near_dup_threshold: int,
) -> list[int]:
    parents = list(range(len(records)))

    def find(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def union(left: int, right: int) -> None:
        left_root = find(left)
        right_root = find(right)
        if left_root != right_root:
            parents[right_root] = left_root

    for left in range(len(records)):
        left_hash = records[left].get("perceptual_hash")
        if left_hash is None:
            continue
        for right in range(left):
            right_hash = records[right].get("perceptual_hash")
            if right_hash is not None and (left_hash ^ right_hash).bit_count() <= near_dup_threshold:
                union(left, right)

    sizes: dict[int, int] = {}
    for index in range(len(records)):
        root = find(index)
        sizes[root] = sizes.get(root, 0) + 1
    return sorted(sizes.values(), reverse=True)


def _load_checklist_reports(paths: list[str | Path]) -> tuple[
    dict[tuple[str, str], set[tuple[str, str]]],
    list[str],
    int,
    int,
    list[dict[str, Any]],
    dict[str, dict[str, set[str]]],
]:
    allowed: dict[tuple[str, str], set[tuple[str, str]]] = {}
    resolved_paths: list[str] = []
    confirmed = 0
    unconfirmed = 0
    errors: list[dict[str, Any]] = []
    gui_frames: dict[str, dict[str, set[str]]] = {}
    for raw_path in paths:
        path = Path(raw_path).resolve()
        resolved_paths.append(str(path))
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            errors.append({"report": str(path), "error": f"{type(exc).__name__}: {exc}"})
            continue
        if not isinstance(data, dict) or data.get("schema_version") != 1:
            errors.append({"report": str(path), "error": "ValueError: 清单报告格式不受支持"})
            continue
        if not isinstance(data.get("results"), list):
            errors.append({"report": str(path), "error": "ValueError: 清单报告缺少 results"})
            continue
        if data.get("preflight_checked") is not True or not isinstance(data.get("preflight"), dict):
            errors.append({"report": str(path), "error": "ValueError: 清单报告缺少通过的采集前检查"})
            continue
        if data.get("input_controller_created") or data.get("keyboard_mouse_input_sent"):
            errors.append({"report": str(path), "error": "ValueError: 清单报告包含输入行为"})
            continue
        preflight = data["preflight"]
        if preflight.get("input_controller_created") or preflight.get("keyboard_mouse_input_sent"):
            errors.append({"report": str(path), "error": "ValueError: 预检报告包含输入行为"})
            continue
        for result in data["results"]:
            if not isinstance(result, dict) or result.get("status") not in ("captured", "duplicate"):
                continue
            label = str(result.get("label", ""))
            source_kind = str(result.get("source_kind", ""))
            frame = _record_path(result, path)
            digest = str(result.get("sha256", ""))
            frame_key = digest or str(frame)
            if result.get("confirmed") is not True:
                unconfirmed += 1
                gui_frames.setdefault(label, {}).setdefault("unconfirmed", set()).add(frame_key)
                continue
            if result.get("status") == "duplicate" and result.get("manifest_label") not in (None, "", label):
                errors.append({
                    "report": str(path),
                    "label": label,
                    "error": "ValueError: 重复画面标签与 manifest 标签不一致",
                })
                continue
            if not digest:
                errors.append({"report": str(path), "label": label, "error": "ValueError: 已确认画面缺少 SHA-256"})
                continue
            confirmed += 1
            gui_frames.setdefault(label, {}).setdefault("confirmed", set()).add(digest)
            if source_kind == "fixture":
                continue
            if source_kind not in REAL_SOURCE_KINDS:
                errors.append({
                    "report": str(path),
                    "label": label,
                    "error": f"ValueError: 不支持的 source_kind：{source_kind}",
                })
                continue
            allowed.setdefault((str(frame), digest), set()).add((label, source_kind))
    return allowed, resolved_paths, confirmed, unconfirmed, errors, gui_frames


def audit_manifest_coverage(
    inputs: list[str | Path],
    checklist_path: str | Path = DEFAULT_CHECKLIST,
    min_per_target: int = 1,
    checklist_reports: list[str | Path] | None = None,
    min_independent_groups: int = 1,
    near_dup_threshold: int = 5,
) -> dict[str, Any]:
    if isinstance(min_per_target, bool) or min_per_target < 1:
        raise ValueError("min_per_target 必须为正整数")
    if isinstance(min_independent_groups, bool) or min_independent_groups < 1:
        raise ValueError("min_independent_groups 必须为正整数")
    if isinstance(near_dup_threshold, bool) or not 0 <= near_dup_threshold <= 64:
        raise ValueError("near_dup_threshold 必须在 0..64 之间")
    screens = capture_real_checklist.load_checklist(resolve(checklist_path))
    target_labels = [screen["label"] for screen in screens]
    target_set = set(target_labels)
    manifests = discover_manifests(inputs)
    allowed_records: dict[tuple[str, str], set[tuple[str, str]]] | None = None
    checklist_report_paths: list[str] = []
    confirmed_gui_records = 0
    unconfirmed_gui_records = 0
    gui_frames: dict[str, dict[str, set[str]]] = {}
    if checklist_reports is not None:
        (
            allowed_records,
            checklist_report_paths,
            confirmed_gui_records,
            unconfirmed_gui_records,
            report_errors,
            gui_frames,
        ) = _load_checklist_reports(checklist_reports)
    else:
        report_errors = []

    started = time.perf_counter()
    records_seen = 0
    filtered_unconfirmed_manifest_records = 0
    matched_allowed_records: set[tuple[str, str, str, str]] = set()
    excluded = {"fixture": 0, "unsupported_source": 0, "unknown_label": 0}
    errors: list[dict[str, Any]] = list(report_errors)
    valid_by_label: dict[str, dict[str, list[dict[str, Any]]]] = {
        label: {} for label in target_labels
    }
    fixture_by_label: dict[str, set[str]] = {label: set() for label in target_labels}
    valid_real_records = 0
    window_capture_records = 0
    offline_image_records = 0

    for manifest_path in manifests:
        manifest = capture_real_frame.load_manifest(manifest_path)
        for record in manifest["frames"]:
            records_seen += 1
            label = str(record.get("label", ""))
            source_kind = str(record.get("source_kind", ""))
            if source_kind == "fixture":
                excluded["fixture"] += 1
                digest = str(record.get("sha256", ""))
                if label in target_set and digest:
                    fixture_by_label[label].add(digest)
                continue
            if source_kind not in REAL_SOURCE_KINDS:
                excluded["unsupported_source"] += 1
                continue
            if label not in target_set:
                excluded["unknown_label"] += 1
                continue
            frame_path = _record_path(record, manifest_path)
            expected_hash = str(record.get("sha256", ""))
            record_key = (str(frame_path), expected_hash)
            if allowed_records is not None:
                if (label, source_kind) not in allowed_records.get(record_key, set()):
                    filtered_unconfirmed_manifest_records += 1
                    continue
                matched_allowed_records.add((str(frame_path), expected_hash, label, source_kind))
            base = {
                "manifest": str(manifest_path),
                "label": label,
                "path": str(frame_path),
                "source_kind": source_kind,
            }
            if not frame_path.is_file():
                errors.append({**base, "error": "FileNotFoundError: 画面文件不存在"})
                continue
            try:
                data = frame_path.read_bytes()
            except OSError as exc:
                errors.append({**base, "error": f"{type(exc).__name__}: {exc}"})
                continue
            actual_hash = hashlib.sha256(data).hexdigest()
            if not expected_hash or actual_hash != expected_hash:
                errors.append({
                    **base,
                    "error": "ValueError: 画面 SHA-256 与 manifest 不一致",
                    "expected_sha256": expected_hash,
                    "actual_sha256": actual_hash,
                })
                continue
            try:
                image = capture_real_frame.read_image(frame_path)
            except Exception as exc:
                errors.append({**base, "error": f"{type(exc).__name__}: {exc}"})
                continue
            height, width = image.shape[:2]
            if abs(width / height - 16 / 9) > 1e-6:
                errors.append({
                    **base,
                    "error": f"ValueError: 截图必须为 16:9，实际为 {width}x{height}",
                })
                continue
            item = {
                **base,
                "sha256": actual_hash,
                "perceptual_hash": perceptual_hash(image),
                "width": width,
                "height": height,
                "source_path": str(record.get("source_path", "")),
            }
            valid_by_label[label].setdefault(actual_hash, []).append(item)
            valid_real_records += 1
            if source_kind == "window_capture":
                window_capture_records += 1
            else:
                offline_image_records += 1

    digest_labels: dict[str, set[str]] = {}
    for label, groups in valid_by_label.items():
        for digest in groups:
            digest_labels.setdefault(digest, set()).add(label)
    conflicts = [
        {
            "sha256": digest,
            "labels": sorted(labels),
            "paths": sorted({
                item["path"]
                for label in labels
                for item in valid_by_label[label][digest]
            }),
        }
        for digest, labels in sorted(digest_labels.items())
        if len(labels) > 1
    ]
    duplicate_records = valid_real_records - sum(len(groups) for groups in valid_by_label.values())
    conflict_hashes = {item["sha256"] for item in conflicts}
    for groups in valid_by_label.values():
        for digest in conflict_hashes:
            groups.pop(digest, None)
    targets: list[dict[str, Any]] = []
    for screen in screens:
        label = screen["label"]
        groups = valid_by_label[label]
        records = [item for items in groups.values() for item in items]
        independent_sizes = _independent_group_sizes(
            [items[0] for items in groups.values()],
            near_dup_threshold,
        )
        independent_groups = len(independent_sizes)
        targets.append({
            "label": label,
            "note": screen["note"],
            "real_unique_frames": len(groups),
            "real_independent_groups": independent_groups,
            "independent_group_sizes": independent_sizes,
            "near_duplicate_unique_frames": len(groups) - independent_groups,
            "records_beyond_independent_groups": len(records) - independent_groups,
            "fixture_unique_frames": len(fixture_by_label[label]),
            "confirmed_gui_frames": len(gui_frames.get(label, {}).get("confirmed", set())),
            "unconfirmed_gui_frames": len(gui_frames.get(label, {}).get("unconfirmed", set())),
            "source_kinds": sorted({item["source_kind"] for item in records}),
            "covered": len(groups) >= min_per_target,
            "missing": max(0, min_per_target - len(groups)),
            "independent_covered": independent_groups >= min_independent_groups,
            "independent_missing": max(0, min_independent_groups - independent_groups),
            "sha256s": sorted(groups),
            "paths": sorted({item["path"] for items in groups.values() for item in items}),
        })

    if allowed_records is not None:
        expected_records = {
            (frame, digest, label, source_kind)
            for (frame, digest), pairs in allowed_records.items()
            for label, source_kind in pairs
        }
        for frame, digest, label, source_kind in sorted(expected_records - matched_allowed_records):
            errors.append({
                "path": frame,
                "label": label,
                "source_kind": source_kind,
                "expected_sha256": digest,
                "error": "ValueError: GUI 已确认画面未在 manifest 中找到匹配记录",
            })

    covered = sum(target["covered"] for target in targets)
    missing_targets = [target["label"] for target in targets if not target["covered"]]
    independent_covered = sum(target["independent_covered"] for target in targets)
    independent_missing_targets = [
        target["label"] for target in targets if not target["independent_covered"]
    ]
    real_unique_frames = sum(target["real_unique_frames"] for target in targets)
    real_independent_groups = sum(target["real_independent_groups"] for target in targets)
    return {
        "schema_version": 1,
        "checklist_path": str(resolve(checklist_path)),
        "manifests": [str(path) for path in manifests],
        "checklist_reports": checklist_report_paths,
        "confirmed_gui_records": confirmed_gui_records,
        "unconfirmed_gui_records": unconfirmed_gui_records,
        "confirmed_gui_unique_frames": len(set().union(*(
            gui_frames.get(label, {}).get("confirmed", set()) for label in target_labels
        ))),
        "unconfirmed_gui_unique_frames": len(set().union(*(
            gui_frames.get(label, {}).get("unconfirmed", set()) for label in target_labels
        ))),
        "fixture_unique_frames": len(set().union(*fixture_by_label.values())),
        "filtered_unconfirmed_manifest_records": filtered_unconfirmed_manifest_records,
        "real_source_kinds": sorted(REAL_SOURCE_KINDS),
        "records_seen": records_seen,
        "valid_real_records": valid_real_records,
        "real_unique_frames": real_unique_frames,
        "real_non_battle_unique_frames": real_unique_frames,
        "real_independent_groups": real_independent_groups,
        "near_dup_threshold": near_dup_threshold,
        "min_independent_groups": min_independent_groups,
        "window_capture_records": window_capture_records,
        "offline_image_records": offline_image_records,
        "real_non_battle_samples_added": 0,
        "duplicate_records": duplicate_records,
        "excluded": excluded,
        "conflicts": conflicts,
        "error_count": len(errors),
        "errors": errors,
        "targets_total": len(targets),
        "targets_covered": covered,
        "targets_missing": len(missing_targets),
        "missing_targets": missing_targets,
        "targets_independent_covered": independent_covered,
        "targets_independent_missing": len(independent_missing_targets),
        "independent_missing_targets": independent_missing_targets,
        "targets": targets,
        "gate": {
            "min_per_target": min_per_target,
            "min_independent_groups": min_independent_groups,
            "near_dup_threshold": near_dup_threshold,
            "passed": (
                covered == len(targets)
                and independent_covered == len(targets)
                and not errors
                and not conflicts
            ),
        },
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
    }


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="审计非战斗目标的真实语料覆盖与独立样本组；不连接游戏")
    parser.add_argument(
        "--manifest", nargs="+", action="extend", required=True,
        help="manifest 文件或语料目录；可重复传入",
    )
    parser.add_argument("--checklist", default=DEFAULT_CHECKLIST)
    parser.add_argument("--min-per-target", type=int, default=1)
    parser.add_argument("--min-independent-groups", type=int, default=1,
                        help="每个目标至少需要的 pHash 独立组数；跨训练/验证划分建议至少 2")
    parser.add_argument("--near-dup-threshold", type=int, default=5,
                        help="pHash Hamming 距离阈值，范围 0..64")
    parser.add_argument("--checklist-report", nargs="+", default=None,
                        help="GUI 清单报告；只统计 confirmed=true 且预检通过的记录")
    parser.add_argument("--out", required=True, help="JSON 报告路径")
    args = parser.parse_args(argv)
    if args.min_per_target < 1:
        parser.error("--min-per-target 必须为正整数")
    if args.min_independent_groups < 1:
        parser.error("--min-independent-groups 必须为正整数")
    if not 0 <= args.near_dup_threshold <= 64:
        parser.error("--near-dup-threshold 必须在 0..64 之间")
    try:
        report = audit_manifest_coverage(
            [resolve(item) for item in args.manifest],
            checklist_path=resolve(args.checklist),
            min_per_target=args.min_per_target,
            min_independent_groups=args.min_independent_groups,
            near_dup_threshold=args.near_dup_threshold,
            checklist_reports=[resolve(item) for item in args.checklist_report]
            if args.checklist_report else None,
        )
        output = resolve(args.out)
        capture_real_checklist.write_report(output, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        print(f"REPORT {output}")
        return 0 if report["gate"]["passed"] else 1
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
