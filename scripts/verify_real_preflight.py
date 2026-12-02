"""真实游戏窗口只读预检验收；不创建输入控制器，不发送键鼠输入。"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.config import Config  # noqa: E402
from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.capture.window import (  # noqa: E402
    WindowCapture,
    find_game_window,
    is_foreground,
    is_iconic,
    is_occluded,
    set_dpi_awareness,
)
from scripts.capture_real_checklist import write_report  # noqa: E402


def run_preflight(
    out_dir: str | Path,
    cfg: Config | None = None,
    *,
    wait_seconds: float = 0.0,
    interval_seconds: float = 0.5,
    capture_attempt_limit: int = 1,
) -> tuple[dict[str, Any], int]:
    wait_seconds = float(wait_seconds)
    interval_seconds = float(interval_seconds)
    if not math.isfinite(wait_seconds) or wait_seconds < 0:
        raise ValueError("wait_seconds 必须是非负有限数")
    if not math.isfinite(interval_seconds) or interval_seconds <= 0:
        raise ValueError("interval_seconds 必须是正有限数")
    if isinstance(capture_attempt_limit, bool) or not isinstance(capture_attempt_limit, int) \
            or capture_attempt_limit < 1:
        raise ValueError("capture_attempt_limit 必须是正整数")
    cfg = cfg or Config()
    directory = Path(out_dir).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    report_path = directory / "real_preflight_report.json"
    started = time.perf_counter()
    report: dict[str, Any] = {
        "schema_version": 1,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "wait_seconds": wait_seconds,
        "interval_seconds": interval_seconds,
        "capture_attempt_limit": capture_attempt_limit,
        "attempts": [],
        "capture_attempts": [],
        "window_found": False,
        "capture_succeeded": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "report_path": str(report_path),
    }
    set_dpi_awareness()
    deadline = time.monotonic() + wait_seconds
    window = None
    while True:
        attempt_started = time.perf_counter()
        attempt: dict[str, Any] = {
            "attempt": len(report["attempts"]) + 1,
            "at": datetime.now(timezone.utc).isoformat(),
            "window_found": False,
        }
        try:
            window = find_game_window(
                title_keywords=cfg.get("game.window_title_keywords"),
                class_name=cfg.get("game.window_class", "UnityWndClass"),
            )
            attempt["window_found"] = window is not None
        except Exception as exc:  # noqa: BLE001 - 轮询失败保留证据并继续
            window = None
            attempt.update({"error_type": type(exc).__name__, "error": str(exc)})
        attempt["elapsed_ms"] = round((time.perf_counter() - attempt_started) * 1000, 2)
        report["attempts"].append(attempt)
        report["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 2)
        if window is not None:
            break
        last_error = attempt.get("error_type", "GameWindowNotFoundError")
        last_message = attempt.get("error", "未找到《崩坏：星穹铁道》窗口")
        report.update({"error_type": last_error, "error": last_message})
        if time.monotonic() >= deadline:
            report["finished_at"] = datetime.now(timezone.utc).isoformat()
            write_report(report_path, report)
            return report, 2
        write_report(report_path, report)
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(interval_seconds, remaining))

    report.update({
        "window_found": True,
        "hwnd": int(window.hwnd),
        "title": window.title,
        "class_name": window.class_name,
        "client_size": list(window.client_size),
        "dpi_scale": window.dpi_scale,
        "foreground": is_foreground(window.hwnd),
        "iconic": is_iconic(window.hwnd),
        "occluded": is_occluded(window.hwnd),
    })
    exit_code = 1
    for attempt_index in range(1, capture_attempt_limit + 1):
        capture = None
        attempt_started = time.perf_counter()
        capture_attempt: dict[str, Any] = {
            "attempt": attempt_index,
            "at": datetime.now(timezone.utc).isoformat(),
            "succeeded": False,
        }
        try:
            import cv2

            capture = WindowCapture(hwnd=window.hwnd, background=True, backend="printwindow")
            capture.open()
            image = capture.grab()
            height, width = image.shape[:2]
            if abs(width / height - 16 / 9) > 1e-6:
                raise ValueError(f"截图必须为 16:9，实际为 {width}x{height}")
            ok, encoded = cv2.imencode(".png", image)
            if not ok:
                raise RuntimeError("预检截图编码失败")
            path = directory / f"preflight_{time.time_ns()}.png"
            path.write_bytes(encoded.tobytes())
            report.update({
                "capture_succeeded": True,
                "path": str(path),
                "sha256": hashlib.sha256(encoded.tobytes()).hexdigest(),
                "width": width,
                "height": height,
                "backend": capture.backend,
                "background": True,
            })
            capture_attempt.update({
                "succeeded": True,
                "width": width,
                "height": height,
                "backend": capture.backend,
            })
            exit_code = 0
        except Exception as exc:  # noqa: BLE001 - 抓帧失败保留证据并重试
            capture_attempt.update({"error_type": type(exc).__name__, "error": str(exc)})
            report.update({"error_type": type(exc).__name__, "error": str(exc)})
        finally:
            if capture is not None:
                capture.close()
        capture_attempt["elapsed_ms"] = round((time.perf_counter() - attempt_started) * 1000, 2)
        report["capture_attempts"].append(capture_attempt)
        report["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 2)
        if exit_code == 0:
            report.pop("error_type", None)
            report.pop("error", None)
            write_report(report_path, report)
            break
        write_report(report_path, report)
        if attempt_index < capture_attempt_limit:
            time.sleep(interval_seconds)
    report["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 2)
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    write_report(report_path, report)
    return report, exit_code


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="真实窗口只读预检验收；不发送键鼠输入")
    parser.add_argument("--out-dir", default="data/reports/iteration107_cli_preflight_defaults")
    parser.add_argument("--config", default="", help="配置文件路径；默认读取 config/config.yaml")
    parser.add_argument("--wait-seconds", type=float, default=None)
    parser.add_argument("--interval-seconds", type=float, default=None)
    parser.add_argument("--capture-attempts", type=int, default=None)
    args = parser.parse_args(argv)
    cfg = Config.load(args.config or None)
    report, exit_code = run_preflight(
        args.out_dir,
        cfg,
        wait_seconds=(
            args.wait_seconds
            if args.wait_seconds is not None
            else float(cfg.get("game.preflight_wait_seconds", 5.0))
        ),
        interval_seconds=(
            args.interval_seconds
            if args.interval_seconds is not None
            else float(cfg.get("game.preflight_interval_seconds", 0.5))
        ),
        capture_attempt_limit=(
            args.capture_attempts
            if args.capture_attempts is not None
            else int(cfg.get("game.preflight_capture_attempts", 3))
        ),
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
