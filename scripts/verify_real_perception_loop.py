"""真实模式只读截图→识别→DRY-RUN 决策验收；不创建输入控制器。"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from astralpilot.core.config import Config  # noqa: E402
from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.core.types import Frame, LOGICAL_H, LOGICAL_W  # noqa: E402
from astralpilot.gui.workers import OFFLINE_TASK_IDS, OfflinePerceptionWorker  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402
from scripts.verify_real_mode import save_perception_png  # noqa: E402
from scripts.verify_real_preflight import run_preflight  # noqa: E402


def _fixture_preflight(image_path: Path, directory: Path, cfg: Config) -> dict[str, Any]:
    image = cv2.imdecode(np.fromfile(str(image_path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"夹具图片无法读取：{image_path}")
    height, width = image.shape[:2]
    aspect_ratio_error = abs(width / height - 16 / 9) / (16 / 9)
    if aspect_ratio_error > 1e-3:
        raise ValueError(
            f"夹具图片必须为 16:9（相对误差不超过0.1%），实际为 {width}x{height}，"
            f"相对误差 {aspect_ratio_error:.4%}"
        )
    target = directory / "capture.png"
    shutil.copyfile(image_path, target)
    return {
        "schema_version": 1,
        "source_kind": "fixture",
        "window_found": False,
        "capture_succeeded": True,
        "path": str(target),
        "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        "width": width,
        "height": height,
        "wait_seconds": float(cfg.get("game.preflight_wait_seconds", 5.0)),
        "interval_seconds": float(cfg.get("game.preflight_interval_seconds", 0.5)),
        "capture_attempt_limit": int(cfg.get("game.preflight_capture_attempts", 3)),
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    }


def _validate_logical_rects(result: dict[str, Any]) -> None:
    for group in ("templates", "ocr"):
        for item in result.get(group) or []:
            rect = item.get("rect")
            if not isinstance(rect, (list, tuple)) or len(rect) != 4:
                raise RuntimeError(f"{group} 矩形格式非法: {rect}")
            x, y, w, h = (int(value) for value in rect)
            if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > LOGICAL_W or y + h > LOGICAL_H:
                raise RuntimeError(f"{group} 矩形超出 {LOGICAL_W}x{LOGICAL_H} 逻辑坐标范围: {rect}")


def run_loop(
    out_dir: str | Path,
    cfg: Config,
    *,
    task_id: str = "daily",
    fixture_image: str | Path | None = None,
    wait_seconds: float | None = None,
    interval_seconds: float | None = None,
    capture_attempt_limit: int | None = None,
) -> tuple[dict[str, Any], int]:
    directory = Path(out_dir).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    report_path = directory / "real_perception_loop_report.json"
    report: dict[str, Any] = {
        "schema_version": 1,
        "mode": "read_only_perception_loop",
        "task_id": task_id,
        "capture_source": "fixture" if fixture_image else "real_window",
        "real_game_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "dry_run": True,
        "input_sent": False,
        "report_path": str(report_path),
    }
    try:
        if fixture_image:
            preflight = _fixture_preflight(Path(fixture_image).resolve(), directory, cfg)
        else:
            preflight, exit_code = run_preflight(
                directory / "preflight",
                cfg,
                wait_seconds=(
                    wait_seconds if wait_seconds is not None
                    else float(cfg.get("game.preflight_wait_seconds", 5.0))
                ),
                interval_seconds=(
                    interval_seconds if interval_seconds is not None
                    else float(cfg.get("game.preflight_interval_seconds", 0.5))
                ),
                capture_attempt_limit=(
                    capture_attempt_limit if capture_attempt_limit is not None
                    else int(cfg.get("game.preflight_capture_attempts", 3))
                ),
            )
            report["real_game_connected"] = exit_code == 0
            if exit_code != 0:
                report.update({"preflight": preflight, "error_type": preflight.get("error_type"),
                               "error": preflight.get("error")})
                write_report(report_path, report)
                return report, exit_code
        report["preflight"] = preflight
        results: list[dict[str, Any]] = []
        errors: list[str] = []
        worker = OfflinePerceptionWorker(cfg, str(preflight["path"]), task_id)
        worker.done.connect(results.append)
        worker.failed.connect(errors.append)
        worker.run()
        if errors:
            raise RuntimeError(errors[0])
        if len(results) != 1:
            raise RuntimeError(f"感知 worker 返回数量异常：{len(results)}")
        result = results[0]
        _validate_logical_rects(result)
        decisions = result.get("decisions")
        if task_id == "all":
            if not isinstance(decisions, dict) or set(decisions) != set(OFFLINE_TASK_IDS):
                raise RuntimeError("四任务决策映射不完整")
            for decision_task_id, task_decision in decisions.items():
                if not isinstance(task_decision, dict) \
                        or task_decision.get("dry_run") is not True \
                        or task_decision.get("input_sent") is not False:
                    raise RuntimeError(f"{decision_task_id} 决策不是禁止输入的 DRY-RUN")
            decision = None
        else:
            decision = result.get("decision") or {}
            if decision.get("dry_run") is not True or decision.get("input_sent") is not False:
                raise RuntimeError("决策结果不是禁止输入的 DRY-RUN")
        image = cv2.imdecode(np.fromfile(str(preflight["path"]), dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError("预检截图无法解码")
        annotated = directory / f"perception_{time.time_ns()}.png"
        save_perception_png(annotated, Frame(image=image, seq=1, source=str(preflight["path"])), result)
        report.update({
            "perception": result,
            "decision": decision,
            "decisions": decisions,
            "annotated_path": str(annotated),
            "coordinate_contract": {
                "recognition_space": "logical",
                "logical_size": [LOGICAL_W, LOGICAL_H],
                "capture_size": [int(preflight["width"]), int(preflight["height"])],
                "rect_fields": ["templates", "ocr"],
                "real_input_conversion": "Frame.to_real",
            },
            "dry_run": True,
            "input_sent": False,
        })
        write_report(report_path, report)
        return report, 0
    except Exception as exc:  # noqa: BLE001 - 验收失败必须保留 JSON 证据
        report.update({"error_type": type(exc).__name__, "error": str(exc)})
        write_report(report_path, report)
        return report, 1


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="真实模式只读截图→识别→DRY-RUN 决策验收")
    parser.add_argument("--out-dir", default="data/reports/iteration109_task_decision_compare")
    parser.add_argument("--config", default="")
    parser.add_argument("--task", choices=(*OFFLINE_TASK_IDS, "all"), default="daily")
    parser.add_argument("--fixture-image", default="")
    parser.add_argument("--wait-seconds", type=float, default=None)
    parser.add_argument("--interval-seconds", type=float, default=None)
    parser.add_argument("--capture-attempts", type=int, default=None)
    args = parser.parse_args(argv)
    cfg = Config.load(args.config or None)
    report, exit_code = run_loop(
        args.out_dir,
        cfg,
        task_id=args.task,
        fixture_image=args.fixture_image or None,
        wait_seconds=args.wait_seconds,
        interval_seconds=args.interval_seconds,
        capture_attempt_limit=args.capture_attempts,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
