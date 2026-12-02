"""用户真实截图受控训练入口；前置不足时失败关闭。"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.perception.uinet.train import TrainConfig, train  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402
from scripts.preflight_user_screenshot_training import (  # noqa: E402
    preflight_user_screenshot_training,
)
from scripts.queue_audited_candidates import _manifest_lock  # noqa: E402

TRAIN_LOCK = ROOT / "data/.user_screenshot_training.lock"


def _training_report(
    *,
    status: str,
    root: Path,
    model_dir: Path,
    out_report: Path,
    preflight: dict[str, Any] | None,
    error: str = "",
    train_report: dict[str, Any] | None = None,
    started: float,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "mode": "user_screenshot_controlled_training",
        "root": str(root),
        "status": status,
        "model_trained": status == "trained",
        "model_path": str(model_dir) if status == "trained" else None,
        "preflight": preflight,
        "train_report": train_report,
        "error": error,
        "out_report": str(out_report),
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "dataset_imported": False,
        "coverage_counted": False,
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
    }


def _train_user_screenshot_model(
    root: str | Path,
    *,
    dataset_build_report: str | Path,
    evaluation_report: str | Path,
    model_dir: str | Path,
    out_report: str | Path,
    epochs: int = 5,
    device: str = "auto",
    export_onnx: bool = False,
) -> dict[str, Any]:
    if isinstance(epochs, bool) or epochs < 1:
        raise ValueError("epochs 必须为正整数")
    if device not in ("auto", "cpu", "cuda"):
        raise ValueError("device 必须为 auto/cpu/cuda")
    started = time.perf_counter()
    root = Path(root).expanduser().resolve()
    model_dir = Path(model_dir).expanduser().resolve()
    out_report = Path(out_report).expanduser().resolve()
    if model_dir.exists():
        raise FileExistsError(f"模型目录已存在，拒绝覆盖：{model_dir}")
    if out_report.exists():
        raise FileExistsError(f"训练报告已存在，拒绝覆盖：{out_report}")
    preflight_path = out_report.with_name(f"{out_report.stem}.preflight{out_report.suffix}")

    try:
        preflight = preflight_user_screenshot_training(
            root,
            dataset_build_report=dataset_build_report,
            evaluation_report=evaluation_report,
            out_report=preflight_path,
        )
    except Exception as exc:  # noqa: BLE001 - 前置异常必须失败关闭
        report = _training_report(
            status="preflight_error",
            root=root,
            model_dir=model_dir,
            out_report=out_report,
            preflight=None,
            error=f"{type(exc).__name__}: {exc}",
            started=started,
        )
        write_report(out_report, report)
        return report

    if preflight.get("allowed_to_train") is not True:
        report = _training_report(
            status="preflight_blocked",
            root=root,
            model_dir=model_dir,
            out_report=out_report,
            preflight=preflight,
            started=started,
        )
        write_report(out_report, report)
        return report

    dataset_path = str(preflight.get("dataset_path") or "")
    if not dataset_path or not Path(dataset_path).is_dir():
        report = _training_report(
            status="preflight_blocked",
            root=root,
            model_dir=model_dir,
            out_report=out_report,
            preflight=preflight,
            error="前置报告的数据集路径不存在",
            started=started,
        )
        write_report(out_report, report)
        return report

    model_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{model_dir.name}.training-", dir=model_dir.parent))
    published = False
    try:
        cfg = TrainConfig(
            epochs=epochs,
            device=device,
            out_dir=str(staging),
            require_val_coverage=True,
            export_onnx=export_onnx,
        )
        train_report = train([dataset_path], cfg)
        checkpoint = staging / "uinet.pt"
        report_path = staging / "train_report.json"
        stored_report = json.loads(report_path.read_text(encoding="utf-8"))
        if (
            not checkpoint.is_file()
            or checkpoint.stat().st_size == 0
            or stored_report.get("validation_coverage", {}).get("ok") is not True
        ):
            raise ValueError("训练产物或验证覆盖报告不完整")
        if model_dir.exists():
            raise FileExistsError(f"模型目录在训练期间被创建，拒绝覆盖：{model_dir}")
        staging.replace(model_dir)
        published = True
        report = _training_report(
            status="trained",
            root=root,
            model_dir=model_dir,
            out_report=out_report,
            preflight=preflight,
            train_report=train_report,
            started=started,
        )
        write_report(out_report, report)
        return report
    except Exception as exc:  # noqa: BLE001 - 训练失败必须清理临时产物
        if not published and staging.exists():
            shutil.rmtree(staging)
        report = _training_report(
            status="training_failed",
            root=root,
            model_dir=model_dir,
            out_report=out_report,
            preflight=preflight,
            error=f"{type(exc).__name__}: {exc}",
            started=started,
        )
        write_report(out_report, report)
        return report


def train_user_screenshot_model(
    root: str | Path,
    **kwargs: Any,
) -> dict[str, Any]:
    with _manifest_lock(TRAIN_LOCK):
        return _train_user_screenshot_model(root, **kwargs)


def training_exit_code(report: dict[str, Any]) -> int:
    return 0 if report.get("status") == "trained" and report.get("model_trained") is True else 1


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="复验前置条件后训练用户真实截图模型；不连接游戏")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--dataset-build-report", required=True)
    parser.add_argument("--evaluation-report", required=True)
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--out-report", required=True)
    parser.add_argument("--epochs", type=int, default=5)
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    parser.add_argument("--export-onnx", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = train_user_screenshot_model(
            args.root,
            dataset_build_report=args.dataset_build_report,
            evaluation_report=args.evaluation_report,
            model_dir=args.model_dir,
            out_report=args.out_report,
            epochs=args.epochs,
            device=args.device,
            export_onnx=args.export_onnx,
        )
        print(json.dumps({
            "status": report["status"],
            "model_trained": report["model_trained"],
            "model_path": report["model_path"],
            "blocking_checks": (report.get("preflight") or {}).get("blocking_checks"),
            "error": report["error"],
            "report": str(Path(args.out_report).resolve()),
        }, ensure_ascii=False, indent=2))
        return training_exit_code(report)
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
