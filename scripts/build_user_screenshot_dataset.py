"""汇总用户真实截图批次为可训练数据集；不足独立组时失败关闭。"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
import traceback
from collections import defaultdict
from pathlib import Path
from typing import Any

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.learning.jsonl_dataset import import_labels_jsonl  # noqa: E402
from astralpilot.perception.image_hash import perceptual_hash  # noqa: E402
from scripts.audit_objective_completion import _validate_user_screenshot_batch  # noqa: E402
from scripts.audit_real_coverage import _independent_group_sizes  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402
from scripts.evaluate_reviewed_candidate_imports import deduplicate_samples  # noqa: E402
from scripts.evaluate_user_screenshot_imports import discover_batch_reports  # noqa: E402
from scripts.queue_audited_candidates import _manifest_lock  # noqa: E402

BUILD_LOCK = ROOT / "data/.user_screenshot_dataset.lock"
DEFAULT_IMPORT_ROOT = "data/user_screenshot_imports"


def _load_batches(
    report_paths: list[Path],
) -> tuple[list[dict[str, Any]], list[Path], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    samples: list[dict[str, Any]] = []
    jsonl_paths: list[Path] = []
    excluded: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    for report_path in report_paths:
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
            if isinstance(report, dict) and report.get("fixture") is True:
                excluded.append({"report": str(report_path), "reason": "fixture"})
                continue
            validated = _validate_user_screenshot_batch(report_path)
            samples.extend(validated["frames"])
            jsonl_paths.append(Path(str(report.get("jsonl_path") or "")).expanduser().resolve())
            rows.append({
                "report": str(report_path),
                "label": validated["label"],
                "images": validated["images"],
                "imported": validated["imported"],
            })
        except Exception as exc:  # noqa: BLE001 - 任一坏批次都阻止发布
            errors.append({"report": str(report_path), "error": f"{type(exc).__name__}: {exc}"})
    return samples, jsonl_paths, excluded, errors, rows


def _hash_samples(samples: list[dict[str, Any]]) -> list[dict[str, Any]]:
    hashed: list[dict[str, Any]] = []
    for sample in samples:
        image = cv2.imread(str(sample["path"]), cv2.IMREAD_COLOR)
        if image is None or image.size == 0:
            raise ValueError(f"截图无法解码：{sample['path']}")
        hashed.append({**sample, "perceptual_hash": perceptual_hash(image)})
    return hashed


def _validate_output_paths(
    import_root: Path,
    dataset_dir: Path,
    out_report: Path,
) -> None:
    if dataset_dir == out_report or dataset_dir.is_relative_to(out_report) or out_report.is_relative_to(dataset_dir):
        raise ValueError("数据集目录与报告路径不能相同或互相嵌套")
    if dataset_dir.is_relative_to(import_root) or out_report.is_relative_to(import_root):
        raise ValueError("发布路径不能位于用户导入根目录内")
    if dataset_dir.exists() and (not dataset_dir.is_dir() or any(dataset_dir.iterdir())):
        raise FileExistsError(f"数据集目录必须不存在或为空：{dataset_dir}")
    if out_report.exists():
        raise FileExistsError(f"构建报告已存在，拒绝覆盖：{out_report}")


def _build_user_screenshot_dataset(
    import_root: str | Path = DEFAULT_IMPORT_ROOT,
    *,
    dataset_dir: str | Path,
    out_report_path: str | Path,
    min_independent_groups: int = 2,
    near_dup_threshold: int = 5,
) -> dict[str, Any]:
    if isinstance(min_independent_groups, bool) or min_independent_groups < 1:
        raise ValueError("min_independent_groups 必须为正整数")
    if isinstance(near_dup_threshold, bool) or not 0 <= near_dup_threshold <= 64:
        raise ValueError("near_dup_threshold 必须在 0..64 之间")
    started = time.perf_counter()
    import_root = Path(import_root).expanduser().resolve()
    dataset_dir = Path(dataset_dir).expanduser().resolve()
    out_report = Path(out_report_path).expanduser().resolve()
    _validate_output_paths(import_root, dataset_dir, out_report)
    report_paths = discover_batch_reports(import_root)
    loaded, jsonl_paths, excluded, errors, batch_rows = _load_batches(report_paths)
    if not errors and loaded:
        try:
            loaded = _hash_samples(loaded)
        except Exception as exc:  # noqa: BLE001 - 解码失败必须进入报告
            errors.append({"error": f"{type(exc).__name__}: {exc}"})
    deduplicated, duplicate_exclusions, conflicts = deduplicate_samples(loaded) if loaded else ([], [], [])
    excluded.extend(duplicate_exclusions)
    errors.extend(conflicts)

    by_label: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sample in deduplicated:
        by_label[str(sample["label"])].append(sample)
    per_label: dict[str, Any] = {}
    for label, samples in sorted(by_label.items()):
        sizes = _independent_group_sizes(samples, near_dup_threshold)
        per_label[label] = {
            "unique_frames": len(samples),
            "independent_groups": len(sizes),
            "independent_group_sizes": sizes,
            "ready": len(sizes) >= min_independent_groups,
        }
    gate_passed = bool(deduplicated) and not errors and all(item["ready"] for item in per_label.values())
    if errors:
        status = "invalid_user_batches"
    elif not deduplicated:
        status = "no_user_screenshot_batches"
    elif not gate_passed:
        status = "insufficient_independent_groups"
    else:
        status = "ready_for_training"

    imported: dict[str, Any] | None = None
    if gate_passed:
        try:
            imported = import_labels_jsonl(jsonl_paths, dataset_dir, check_dataset=True)
            if imported.get("dataset_check", {}).get("loadable") is not True:
                raise ValueError("汇总数据集无法被 UiDataset 读取")
        except Exception as exc:
            if dataset_dir.exists():
                shutil.rmtree(dataset_dir)
            errors.append({"error": f"{type(exc).__name__}: {exc}"})
            status = "dataset_publication_failed"
            gate_passed = False

    report = {
        "schema_version": 1,
        "mode": "user_screenshot_dataset_build",
        "import_root": str(import_root),
        "status": status,
        "ready_for_training": gate_passed and not errors,
        "batches_seen": len(report_paths),
        "batches": batch_rows,
        "unique_frames": len(deduplicated),
        "per_label": per_label,
        "min_independent_groups": min_independent_groups,
        "near_dup_threshold": near_dup_threshold,
        "excluded": excluded,
        "conflicts": conflicts,
        "errors": errors,
        "dataset_path": str(dataset_dir) if imported else None,
        "dataset": imported,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "game_window_connected": False,
        "model_trained": False,
        "coverage_counted": False,
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
    }
    write_report(out_report, report)
    return report


def build_user_screenshot_dataset(
    import_root: str | Path,
    **kwargs: Any,
) -> dict[str, Any]:
    with _manifest_lock(BUILD_LOCK):
        return _build_user_screenshot_dataset(import_root, **kwargs)


def build_exit_code(report: dict[str, Any]) -> int:
    return 0 if report.get("ready_for_training") is True else 1


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="汇总用户真实截图为可训练数据集；独立组不足时失败关闭")
    parser.add_argument("--import-root", default=DEFAULT_IMPORT_ROOT)
    parser.add_argument("--dataset-dir", required=True)
    parser.add_argument("--out-report", required=True)
    parser.add_argument("--min-independent-groups", type=int, default=2)
    parser.add_argument("--near-dup-threshold", type=int, default=5)
    args = parser.parse_args(argv)
    try:
        report = build_user_screenshot_dataset(
            args.import_root,
            dataset_dir=args.dataset_dir,
            out_report_path=args.out_report,
            min_independent_groups=args.min_independent_groups,
            near_dup_threshold=args.near_dup_threshold,
        )
        print(json.dumps({
            "status": report["status"],
            "ready_for_training": report["ready_for_training"],
            "batches_seen": report["batches_seen"],
            "unique_frames": report["unique_frames"],
            "per_label": report["per_label"],
            "errors": report["errors"],
            "report": str(Path(args.out_report).resolve()),
        }, ensure_ascii=False, indent=2))
        return build_exit_code(report)
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
