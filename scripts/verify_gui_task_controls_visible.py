"""在可见 Windows GUI 中验证 mock 任务的暂停、恢复与停止。"""

from __future__ import annotations

import argparse
import atexit
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()


def _process(app, seconds: float = 0.05) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)


def _wait_until(app, predicate: Callable[[], bool], timeout: float, description: str) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.02)
    raise TimeoutError(f"{description}超过 {timeout:.1f} 秒")


def _wait_for_stable_steps(app, engine: Any, timeout: float = 5.0) -> int:
    deadline = time.monotonic() + timeout
    previous = -1
    stable = 0
    while time.monotonic() < deadline:
        app.processEvents()
        current = len(engine.history)
        stable = stable + 1 if current == previous else 0
        if stable >= 3:
            return current
        previous = current
        time.sleep(0.05)
    raise TimeoutError("暂停后引擎步数未稳定")


def _state(page, ctx) -> dict[str, Any]:
    engine = ctx.engine
    return {
        "status_label": page.status_label.text(),
        "engine_running": bool(engine and engine.state.running),
        "engine_paused": bool(engine and engine.state.paused),
        "stop_requested": bool(engine and engine.state.stop_requested),
        "history_steps": len(engine.history) if engine is not None else 0,
        "start_enabled": page.btn_start.isEnabled(),
        "pause_enabled": page.btn_pause.isEnabled(),
        "resume_enabled": page.btn_resume.isEnabled(),
        "stop_enabled": page.btn_stop.isEnabled(),
        "mode_enabled": page.mode_combo.isEnabled(),
    }


def _screenshot(app, window, page, path: Path) -> dict[str, Any]:
    from PySide6.QtCore import QPoint

    window.raise_()
    window.activateWindow()
    controls_y = page.btn_start.mapTo(page.body, QPoint(0, 0)).y()
    page.verticalScrollBar().setValue(max(0, controls_y - 80))
    _process(app, 0.15)
    pixmap = app.primaryScreen().grabWindow(window.winId())
    if pixmap.isNull() or not pixmap.save(str(path)):
        raise RuntimeError(f"可见 GUI 截图保存失败：{path}")
    data = path.read_bytes()
    status_path = path.with_name(f"{path.stem}_status.png")
    status_pixmap = page.status_label.grab()
    if status_pixmap.isNull() or not status_pixmap.save(str(status_path)):
        raise RuntimeError(f"GUI 状态标签截图保存失败：{status_path}")
    status_data = status_path.read_bytes()
    return {
        "path": str(path),
        "bytes": len(data),
        "width": pixmap.width(),
        "height": pixmap.height(),
        "sha256": hashlib.sha256(data).hexdigest(),
        "status_text": page.status_label.text(),
        "status_path": str(status_path),
        "status_sha256": hashlib.sha256(status_data).hexdigest(),
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="验证可见 GUI 的暂停、恢复与停止")
    parser.add_argument("--out-dir", default="data/reports/gui_task_controls_visible")
    parser.add_argument("--scenario", default="daily",
                        choices=["sandbox", "daily", "main_story", "chest", "farming", "stress"])
    parser.add_argument("--task", default="daily",
                        choices=["daily", "main_story", "chest", "farming"])
    parser.add_argument("--max-steps", type=int, default=150)
    parser.add_argument("--pause-after", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=180.0)
    args = parser.parse_args(argv)
    if args.max_steps < 1 or not 1 <= args.pause_after < args.max_steps:
        parser.error("需要 1 <= pause-after < max-steps")
    if args.timeout <= 0:
        parser.error("timeout 必须大于 0")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        raise RuntimeError("此验证必须使用可见 Windows 窗口，不能设置 QT_QPA_PLATFORM=offscreen")
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from astralpilot.action.mock import MockController
    from astralpilot.capture.replay import SyntheticCapture
    from astralpilot.gui.app import create_app
    from astralpilot.gui.context import GuiContext
    from astralpilot.memory.experience import ExperienceStore
    from astralpilot.runtime.bootstrap import build_stack

    ctx = GuiContext()
    ctx.store.close()
    db_path = out_dir / "experience.db"
    ctx.store = ExperienceStore(db_path)

    def isolated_mock_stack(mode: str, scenario: str = "daily"):
        if mode != "mock":
            raise RuntimeError("可见控制验证只允许 mock 模式")
        env = ctx.ensure_mock_env(scenario)
        stack = build_stack(env=env, overrides={"learning.db_path": str(db_path)})
        ctx.stack = stack
        ctx.mode = "mock"
        return stack

    ctx.ensure_stack = isolated_mock_stack
    app, window = create_app(ctx)
    window.resize(1600, 900)
    window.showNormal()
    window.raise_()
    window.activateWindow()
    window.switch_to_index(1)
    page = window.tasks
    page.mode_combo.setCurrentIndex(0)
    page.scenario_combo.setCurrentIndex(page.scenario_combo.findData(args.scenario))
    page.steps_spin.setValue(args.max_steps)
    for task_id, editor in page.editors.items():
        editor.check.setChecked(task_id == args.task)
    cleanup_state = {"done": False}

    def cleanup() -> None:
        if cleanup_state["done"]:
            return
        cleanup_state["done"] = True
        worker = page.worker
        engine = ctx.engine
        if worker is not None and worker.isRunning():
            worker.abort_chain()
            if engine is not None:
                engine.request_stop()
            worker.wait(8000)
        window.close()
        app.processEvents()
        if ctx.stack is not None:
            ctx.stack["experience"].close()
            ctx.stack["capture"].close()
            ctx.stack["controller"].close()

    atexit.register(cleanup)
    try:
        _process(app, 0.2)
        if not window.isVisible():
            raise RuntimeError("GUI 主窗口没有显示")
        QTest.mouseClick(page.btn_start, Qt.LeftButton)
        _wait_until(
            app,
            lambda: ctx.engine is not None
            and ctx.engine.state.running
            and len(ctx.engine.history) >= args.pause_after
            and page.btn_pause.isEnabled(),
            args.timeout,
            "mock 任务启动",
        )
        running = _state(page, ctx)
        running_shot = _screenshot(app, window, page, out_dir / "task_running.png")

        QTest.mouseClick(page.btn_pause, Qt.LeftButton)
        _wait_until(
            app,
            lambda: ctx.engine.state.paused
            and page.status_label.text() == "已暂停"
            and page.btn_resume.isEnabled(),
            args.timeout,
            "GUI 暂停",
        )
        paused_steps = _wait_for_stable_steps(app, ctx.engine)
        paused = _state(page, ctx)
        paused_shot = _screenshot(app, window, page, out_dir / "task_paused.png")
        _process(app, 0.35)
        pause_stable = len(ctx.engine.history) == paused_steps

        QTest.mouseClick(page.btn_resume, Qt.LeftButton)
        _wait_until(
            app,
            lambda: not ctx.engine.state.paused
            and page.status_label.text() == "运行中"
            and page.btn_pause.isEnabled()
            and len(ctx.engine.history) > paused_steps,
            args.timeout,
            "GUI 恢复",
        )
        resumed = _state(page, ctx)
        resumed_shot = _screenshot(app, window, page, out_dir / "task_resumed.png")

        QTest.mouseClick(page.btn_stop, Qt.LeftButton)
        _wait_until(
            app,
            lambda: page.worker is not None
            and not page.worker.isRunning()
            and ctx.engine is not None
            and not ctx.engine.state.running
            and ctx.engine.state.stop_requested
            and page.btn_start.isEnabled(),
            args.timeout,
            "GUI 停止",
        )
        _process(app, 0.2)
        stopped = _state(page, ctx)
        stopped_shot = _screenshot(app, window, page, out_dir / "task_stopped.png")
        if paused_shot["sha256"] == running_shot["sha256"]:
            raise RuntimeError("暂停截图与运行截图相同，控制行可能未被捕获")
        if stopped_shot["sha256"] == resumed_shot["sha256"]:
            raise RuntimeError("停止截图与恢复截图相同，控制行可能未被捕获")
        if paused_shot["status_sha256"] == running_shot["status_sha256"]:
            raise RuntimeError("暂停状态标签与运行状态标签相同")
        if stopped_shot["status_sha256"] == resumed_shot["status_sha256"]:
            raise RuntimeError("停止状态标签与恢复状态标签相同")
        progress = page.last_progress
        progress_status = getattr(getattr(progress, "status", None), "value", None)
        progress_message = str(getattr(progress, "message", "") or "")
        stack = ctx.stack or {}
        controller = stack.get("controller")
        capture = stack.get("capture")
        if not isinstance(controller, MockController) or not isinstance(capture, SyntheticCapture):
            raise RuntimeError("验证过程出现非 mock 控制器或非合成截图源")
        if not pause_stable:
            raise RuntimeError("暂停期间引擎步数继续增长")
        if progress_status != "paused" or "停止" not in progress_message:
            raise RuntimeError(f"停止结果异常：status={progress_status}, message={progress_message}")
        if page.recovery_card.isVisible():
            raise RuntimeError("用户停止后错误显示任务失败恢复卡")
        if not controller.history:
            raise RuntimeError("MockController 没有执行任何动作")

        payload = {
            "scenario": args.scenario,
            "task": args.task,
            "max_steps": args.max_steps,
            "pause_after": args.pause_after,
            "running": running,
            "paused": paused,
            "paused_steps": paused_steps,
            "pause_stable": pause_stable,
            "resumed": resumed,
            "stopped": stopped,
            "final_task_status": progress_status,
            "final_task_message": progress_message,
            "recovery_card_visible": page.recovery_card.isVisible(),
            "mock_input_count": len(controller.history),
            "controller_backend": controller.name,
            "capture_backend": capture.name,
            "real_game_connected": False,
            "real_controller_created": False,
            "keyboard_mouse_input_sent_to_game": False,
            "screenshots": {
                "running": running_shot,
                "paused": paused_shot,
                "resumed": resumed_shot,
                "stopped": stopped_shot,
            },
        }
        report_path = out_dir / "gui_task_controls_report.json"
        report_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
        )
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    finally:
        cleanup()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        import traceback

        traceback.print_exc()
        raise SystemExit(1)
