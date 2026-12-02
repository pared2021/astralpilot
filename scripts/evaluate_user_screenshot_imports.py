"""评测用户显式导入的真实截图批次；不连接游戏、不训练模型。"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from scripts.audit_objective_completion import _validate_user_screenshot_batch  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402
from scripts.evaluate_real_samples import evaluate_samples, summarize, summarize_nn  # noqa: E402
from scripts.evaluate_reviewed_candidate_imports import (  # noqa: E402
    deduplicate_samples,
    summarize_ood,
)
from scripts.verify_real_mode import RealPerceptionRunner  # noqa: E402

DEFAULT_IMPORT_ROOT = "data/user_screenshot_imports"


def discover_batch_reports(import_root: str | Path) -> list[Path]:
    root = Path(import_root).expanduser().resolve()
    if not root.exists():
        return []
    if not root.is_dir():
        raise ValueError(f"导入根目录不是目录：{root}")
    return sorted(
        path for path in root.rglob("import_report.json")
        if path.parent.name != "dataset"
        and (
            path.parent.parent == root
            or path.parent.parent.parent == root
        )
    )


def load_user_samples(
    report_paths: list[Path],
    protected_paths: list[Path] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    samples: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    for report_path in report_paths:
        try:
            if protected_paths is not None:
                protected_paths.append(report_path)
            report = json.loads(report_path.read_text(encoding="utf-8"))
            if isinstance(report, dict) and report.get("fixture") is True:
                excluded.append({"report": str(report_path), "reason": "fixture"})
                continue
            validated = _validate_user_screenshot_batch(report_path)
            if protected_paths is not None:
                for frame in validated["frames"]:
                    protected_paths.extend((
                        Path(frame["path"]),
                        Path(frame["source_path"]),
                        Path(frame["manifest"]),
                    ))
            samples.extend(validated["frames"])
            rows.append({
                "report": str(report_path),
                "report_sha256": hashlib.sha256(report_path.read_bytes()).hexdigest(),
                "label": validated["label"],
                "images": validated["images"],
                "imported": validated["imported"],
                "provenance": validated["frames"][0]["provenance"],
            })
        except Exception as exc:  # noqa: BLE001 - 任一坏批次都使真实门禁失败
            errors.append({"report": str(report_path), "error": f"{type(exc).__name__}: {exc}"})
    return samples, excluded, errors, rows


def _validate_output_path(
    out_path: str | Path,
    *,
    import_root: str | Path,
    assets_root: str | Path,
    protected_paths: list[Path],
    forbid_existing: bool,
) -> Path:
    output = Path(out_path).expanduser().resolve()
    imports = Path(import_root).expanduser().resolve()
    assets = Path(assets_root).expanduser().resolve()
    if output.is_relative_to(imports) or output.is_relative_to(assets):
        raise ValueError("评测输出路径不能写入导入根目录或资产目录")
    if any(output == path.resolve() for path in protected_paths):
        raise ValueError("评测输出路径不能覆盖输入文件")
    if forbid_existing and output.exists():
        raise ValueError("评测输入无效，禁止覆盖已有输出")
    return output


def evaluate_user_imports(
    import_root: str | Path = DEFAULT_IMPORT_ROOT,
    *,
    out_path: str | Path,
    assets_root: str = "assets/templates",
    nn_device: str = "auto",
    min_known_rate: float | None = None,
    runner_factory: Callable[..., Any] = RealPerceptionRunner,
) -> dict[str, Any]:
    if min_known_rate is not None and (
        not math.isfinite(min_known_rate) or not 0 <= min_known_rate <= 1
    ):
        raise ValueError("min_known_rate 必须是 0 到 1 之间的有限数")
    started = time.perf_counter()
    report_paths = discover_batch_reports(import_root)
    protected_paths: list[Path] = []
    loaded, excluded, load_errors, batch_rows = load_user_samples(report_paths, protected_paths)
    deduplicated, duplicate_exclusions, conflicts = deduplicate_samples(loaded)
    excluded.extend(duplicate_exclusions)
    errors = [*load_errors, *conflicts]
    output_path = _validate_output_path(
        out_path,
        import_root=import_root,
        assets_root=assets_root,
        protected_paths=protected_paths,
        forbid_existing=bool(errors),
    )
    frames = evaluate_samples(
        deduplicated,
        assets_root=assets_root,
        nn_device=nn_device,
        runner_factory=runner_factory,
    ) if deduplicated and not errors else []
    frame_errors = [frame for frame in frames if frame.get("error")]
    summary = summarize(frames)
    nn_summary = summarize_nn(frames)
    ood = summarize_ood(frames)
    real_samples = len(deduplicated) if not errors else 0
    fusion_gate_passed = bool(frames) and not errors and not frame_errors and (
        min_known_rate is None or summary["known_match_rate"] >= min_known_rate
    )
    nn_gate_passed = bool(frames) and not errors and not frame_errors and (
        nn_summary["metrics_available"] is True
        and nn_summary["invalid_prediction_samples"] == 0
        and (nn_summary["supported_samples"] or 0) > 0
        and (
            min_known_rate is None
            or nn_summary["supported_known_match_rate"] >= min_known_rate
        )
    )
    gate_passed = fusion_gate_passed and nn_gate_passed
    real_gate_passed = gate_passed and min_known_rate is not None
    if errors:
        status = "invalid_user_imports"
    elif real_samples:
        status = "real_imports_evaluated"
    else:
        status = "no_user_screenshot_imports"
    report = {
        "schema_version": 1,
        "mode": "user_screenshot_import_evaluation",
        "import_root": str(Path(import_root).expanduser().resolve()),
        "assets_root": str(Path(assets_root).resolve()),
        "nn_device": nn_device,
        "batches_seen": len(report_paths),
        "batches": batch_rows,
        "samples_loaded": len(deduplicated),
        "real_samples": real_samples,
        "excluded": excluded,
        "conflicts": conflicts,
        "errors": errors,
        "frames": frames,
        "summary": summary,
        "nn_summary": nn_summary,
        "real_summary": summary,
        "ood": ood,
        "error_count": len(frame_errors),
        "status": status,
        "min_known_rate": min_known_rate,
        "evaluation_passed": gate_passed,
        "nn_evaluation_passed": nn_gate_passed,
        "real_evaluation_passed": real_gate_passed,
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "dataset_imported": False,
        "model_trained": False,
        "coverage_counted": False,
        "corpus_created": False,
    }
    write_report(output_path, report)
    return report


def evaluation_exit_code(report: dict[str, Any]) -> int:
    return 0 if report.get("real_evaluation_passed") is True else 1


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="评测用户真实截图批次；零真实批次或阈值未过均失败关闭")
    parser.add_argument("--import-root", default=DEFAULT_IMPORT_ROOT)
    parser.add_argument("--out", required=True)
    parser.add_argument("--assets-root", default="assets/templates")
    parser.add_argument("--nn-device", choices=("auto", "cuda", "cpu"), default="auto")
    parser.add_argument("--min-known-rate", type=float, default=None)
    args = parser.parse_args(argv)
    try:
        report = evaluate_user_imports(
            args.import_root,
            out_path=args.out,
            assets_root=args.assets_root,
            nn_device=args.nn_device,
            min_known_rate=args.min_known_rate,
        )
        print(json.dumps({
            "report": str(Path(args.out).resolve()),
            "status": report["status"],
            "batches_seen": report["batches_seen"],
            "real_samples": report["real_samples"],
            "evaluation_passed": report["evaluation_passed"],
            "nn_evaluation_passed": report["nn_evaluation_passed"],
            "real_evaluation_passed": report["real_evaluation_passed"],
            "summary": report["summary"],
            "nn_summary": report["nn_summary"],
            "ood": report["ood"],
            "errors": report["errors"],
        }, ensure_ascii=False, indent=2))
        return evaluation_exit_code(report)
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
