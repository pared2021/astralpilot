"""用户真实截图训练前置门禁；只读审计，不启动训练。"""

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

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from scripts.audit_objective_completion import audit_real_corpus, audit_real_imports  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402

SAFETY_FALSE_FIELDS = (
    "game_window_connected",
    "input_controller_created",
    "keyboard_mouse_input_sent",
    "dataset_imported",
    "model_trained",
    "coverage_counted",
    "corpus_created",
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_report(path: Path, mode: str | None) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"报告不存在：{path}")
    report = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(report, dict) or report.get("schema_version") != 1:
        raise ValueError(f"报告 schema_version 无效：{path}")
    if mode is not None and report.get("mode") != mode:
        raise ValueError(f"报告模式无效：{path}")
    return report


def preflight_user_screenshot_training(
    root: str | Path,
    *,
    dataset_build_report: str | Path,
    evaluation_report: str | Path,
    out_report: str | Path,
) -> dict[str, Any]:
    started = time.perf_counter()
    root = Path(root).expanduser().resolve()
    build_path = Path(dataset_build_report).expanduser().resolve()
    evaluation_path = Path(evaluation_report).expanduser().resolve()
    output = Path(out_report).expanduser().resolve()
    if output in (build_path, evaluation_path):
        raise ValueError("前置报告路径不能覆盖输入报告")

    checks: list[dict[str, Any]] = []

    def add(check_id: str, passed: bool, details: dict[str, Any]) -> None:
        checks.append({
            "id": check_id,
            "passed": bool(passed),
            "details": details,
        })

    try:
        corpus = audit_real_corpus(root)
        add("real_independent_corpus", corpus["status"] == "passed", corpus["details"])
    except Exception as exc:  # noqa: BLE001 - 审计异常必须失败关闭
        add("real_independent_corpus", False, {"error": f"{type(exc).__name__}: {exc}"})

    try:
        imports = audit_real_imports(root)
        add("human_confirmed_imports", imports["status"] == "passed", imports["details"])
    except Exception as exc:  # noqa: BLE001
        add("human_confirmed_imports", False, {"error": f"{type(exc).__name__}: {exc}"})

    build: dict[str, Any] | None = None
    try:
        build = _load_report(build_path, "user_screenshot_dataset_build")
        dataset_path = Path(str(build.get("dataset_path") or "")).expanduser().resolve()
        labels_csv = dataset_path / "labels.csv"
        dataset_report_path = dataset_path / "import_report.json"
        dataset_report = _load_report(dataset_report_path, None)
        dataset_ok = (
            build.get("ready_for_training") is True
            and not build.get("errors")
            and dataset_path.is_dir()
            and labels_csv.is_file()
            and dataset_report.get("labels_csv_sha256") == _sha256(labels_csv)
            and build.get("dataset", {}).get("dataset_check", {}).get("loadable") is True
            and dataset_report.get("dataset_check", {}).get("loadable") is True
        )
        add("training_dataset", dataset_ok, {
            "report": str(build_path),
            "dataset_path": str(dataset_path),
            "unique_frames": build.get("unique_frames"),
            "per_label": build.get("per_label"),
        })
    except Exception as exc:  # noqa: BLE001
        add("training_dataset", False, {"error": f"{type(exc).__name__}: {exc}"})

    evaluation: dict[str, Any] | None = None
    try:
        evaluation = _load_report(evaluation_path, "user_screenshot_import_evaluation")
        evaluation_ok = (
            evaluation.get("status") == "real_imports_evaluated"
            and int(evaluation.get("real_samples", 0)) > 0
            and evaluation.get("min_known_rate") is not None
            and evaluation.get("real_evaluation_passed") is True
            and not evaluation.get("errors")
            and all(evaluation.get(field) is False for field in SAFETY_FALSE_FIELDS)
        )
        add("real_model_evaluation", evaluation_ok, {
            "report": str(evaluation_path),
            "real_samples": evaluation.get("real_samples"),
            "min_known_rate": evaluation.get("min_known_rate"),
            "summary": evaluation.get("summary"),
        })
    except Exception as exc:  # noqa: BLE001
        add("real_model_evaluation", False, {"error": f"{type(exc).__name__}: {exc}"})

    expected_import_root = root / "data/user_screenshot_imports"
    build_root = Path(str(build.get("import_root") or "")).expanduser().resolve() if build else None
    evaluation_root = (
        Path(str(evaluation.get("import_root") or "")).expanduser().resolve()
        if evaluation else None
    )
    dataset_labels = set((build or {}).get("per_label", {}))
    evaluation_labels = set((evaluation or {}).get("summary", {}).get("labels", {}))
    binding_ok = (
        build_root == expected_import_root
        and evaluation_root == expected_import_root
        and bool(evaluation_labels)
        and evaluation_labels <= dataset_labels
    )
    add("report_binding", binding_ok, {
        "expected_import_root": str(expected_import_root),
        "dataset_build_root": str(build_root) if build_root else None,
        "evaluation_root": str(evaluation_root) if evaluation_root else None,
        "dataset_labels": sorted(dataset_labels),
        "evaluation_labels": sorted(evaluation_labels),
    })

    blocking = [check["id"] for check in checks if not check["passed"]]
    dataset_path = str(build.get("dataset_path")) if build and build.get("dataset_path") else None
    report = {
        "schema_version": 1,
        "mode": "user_screenshot_training_preflight",
        "root": str(root),
        "allowed_to_train": not blocking,
        "blocking_checks": blocking,
        "checks": checks,
        "dataset_path": dataset_path,
        "dataset_build_report": str(build_path),
        "evaluation_report": str(evaluation_path),
        "dataset_build_report_sha256": _sha256(build_path) if build_path.is_file() else None,
        "evaluation_report_sha256": _sha256(evaluation_path) if evaluation_path.is_file() else None,
        "model_trained": False,
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "dataset_imported": False,
        "coverage_counted": False,
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
    }
    write_report(output, report)
    return report


def preflight_exit_code(report: dict[str, Any]) -> int:
    return 0 if report.get("allowed_to_train") is True else 1


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="审计用户真实截图训练前置条件；不启动训练")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--dataset-build-report", required=True)
    parser.add_argument("--evaluation-report", required=True)
    parser.add_argument("--out-report", required=True)
    args = parser.parse_args(argv)
    try:
        report = preflight_user_screenshot_training(
            args.root,
            dataset_build_report=args.dataset_build_report,
            evaluation_report=args.evaluation_report,
            out_report=args.out_report,
        )
        print(json.dumps({
            "allowed_to_train": report["allowed_to_train"],
            "blocking_checks": report["blocking_checks"],
            "dataset_path": report["dataset_path"],
            "report": str(Path(args.out_report).resolve()),
        }, ensure_ascii=False, indent=2))
        return preflight_exit_code(report)
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
