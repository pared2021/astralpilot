"""在可见 Windows GUI 中验证四条 mock 任务链的完整执行。"""

from __future__ import annotations

import argparse
import atexit
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()


def _process(app, seconds: float = 0.05) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="验证可见 GUI 的四任务 mock 任务链")
    parser.add_argument("--out-dir", default="data/reports/gui_task_chain_visible")
    parser.add_argument("--scenario", default="daily",
                        choices=["sandbox", "daily", "main_story", "chest", "farming", "stress"])
    parser.add_argument("--max-steps", type=int, default=500)
    parser.add_argument("--timeout", type=float, default=600.0)
    args = parser.parse_args(argv)
    if args.max_steps < 1 or args.timeout <= 0:
        parser.error("max-steps 和 timeout 必须大于 0")
    return args


def _capture_terminal(app, window, page, task_id: str, out_dir: Path) -> dict[str, Any]:
    from PySide6.QtCore import QPoint

    controls_y = page.btn_start.mapTo(page.body, QPoint(0, 0)).y()
    page.verticalScrollBar().setValue(max(0, controls_y - 80))
    pixmap = app.primaryScreen().grabWindow(window.winId())
    path = out_dir / f"task_{task_id}_complete.png"
    if pixmap.isNull() or not pixmap.save(str(path)):
        raise RuntimeError(f"任务结束截图保存失败：{path}")
    status_path = out_dir / f"task_{task_id}_status.png"
    status_pixmap = page.status_label.grab()
    if status_pixmap.isNull() or not status_pixmap.save(str(status_path)):
        raise RuntimeError(f"任务状态截图保存失败：{status_path}")
    data = path.read_bytes()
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
    from astralpilot.gui.context import GuiContext, TASK_IDS
    from astralpilot.memory.experience import ExperienceStore
    from astralpilot.runtime.bootstrap import build_stack
    from scripts.run_e2e import evaluate_goals

    ctx = GuiContext()
    ctx.store.close()
    db_path = out_dir / "experience.db"
    ctx.store = ExperienceStore(db_path)

    def isolated_mock_stack(mode: str, scenario: str = "daily"):
        if mode != "mock":
            raise RuntimeError("四任务链验证只允许 mock 模式")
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
        editor.check.setChecked(task_id in TASK_IDS)
    cleanup_state = {"done": False}
    terminal_events: dict[str, dict[str, Any]] = {}
    task_started: dict[str, float] = {}
    task_finished: dict[str, float] = {}
    task_results: dict[str, dict[str, Any]] = {}
    screenshots: dict[str, dict[str, Any]] = {}
    idle_captured: set[str] = set()
    task_order: list[str] = []
    last_terminal_id = ""

    def on_task(data: dict[str, Any]) -> None:
        nonlocal last_terminal_id
        task_id = str(data.get("task_id") or "")
        if not task_id:
            return
        status = str(data.get("status") or "")
        if status == "running" and task_id not in task_started:
            task_started[task_id] = time.monotonic()
        if status in {"success", "failed", "paused", "skipped"}:
            terminal_events[task_id] = dict(data)
            task_finished[task_id] = time.monotonic()
            if task_id not in task_order:
                task_order.append(task_id)
            screenshots[task_id] = _capture_terminal(app, window, page, task_id, out_dir)
            last_terminal_id = task_id

    def on_engine(data: dict[str, Any]) -> None:
        if data.get("state") != "idle" or ctx.engine is None:
            return
        task_id = last_terminal_id
        if not task_id or task_id in idle_captured or task_id not in screenshots:
            return
        screenshots[task_id] = _capture_terminal(app, window, page, task_id, out_dir)
        idle_captured.add(task_id)

    window.bridge.task.connect(on_task)
    window.bridge.engine.connect(on_engine)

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
        window.bridge.task.disconnect(on_task)
        window.bridge.engine.disconnect(on_engine)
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
        deadline = time.monotonic() + args.timeout
        while page.worker is not None and page.worker.isRunning():
            if time.monotonic() > deadline:
                raise TimeoutError(f"四任务链超过 {args.timeout:.1f} 秒")
            app.processEvents()
            time.sleep(0.02)
        if page.worker is None:
            raise RuntimeError("点击开始后没有创建 EngineWorker")
        page.worker.wait(5000)
        _process(app, 0.3)
        for task_id in task_order:
            event = terminal_events[task_id]
            truth_progress = dict(event.get("truth_progress") or {})
            task_results[task_id] = {
                "status": event.get("status"),
                "message": event.get("message"),
                "percent": event.get("percent"),
                "metrics": event.get("metrics") or {},
                "duration_seconds": round(
                    task_finished.get(task_id, time.monotonic())
                    - task_started.get(task_id, time.monotonic()),
                    3,
                ),
                "goal": evaluate_goals(task_id, truth_progress),
                "truth_progress": truth_progress,
                "screenshot": screenshots[task_id],
            }

        stack = ctx.stack or {}
        controller = stack.get("controller")
        capture = stack.get("capture")
        if not isinstance(controller, MockController) or not isinstance(capture, SyntheticCapture):
            raise RuntimeError("验证过程出现非 mock 控制器或非合成截图源")
        expected = list(TASK_IDS)
        final_goals = {
            task_id: task_results[task_id]["goal"]
            for task_id in expected
            if task_id in task_results
        }
        failures = []
        if task_order != expected:
            failures.append(f"任务顺序异常：{task_order}")
        for task_id in expected:
            result = task_results.get(task_id)
            if result is None:
                failures.append(f"缺少任务终态：{task_id}")
                continue
            if result["status"] != "success":
                failures.append(f"任务未成功：{task_id} status={result['status']}")
            if result["goal"]["ratio"] < 1.0:
                failures.append(f"环境目标未达成：{task_id} goal={result['goal']}")
        if failures:
            raise RuntimeError("；".join(failures))

        payload = {
            "scenario": args.scenario,
            "max_steps": args.max_steps,
            "task_order": task_order,
            "tasks": task_results,
            "final_goals": final_goals,
            "last_task_truth_progress": {
                key: value for key, value in ctx.env.progress.items()
                if isinstance(value, (int, float, bool))
            },
            "summary": {
                "successful": len(task_results),
                "total": len(expected),
                "steps": sum(int(item["metrics"].get("steps", 0)) for item in task_results.values()),
                "mock_input_count": len(controller.history),
            },
            "controller_backend": controller.name,
            "capture_backend": capture.name,
            "real_game_connected": False,
            "real_controller_created": False,
            "keyboard_mouse_input_sent_to_game": False,
        }
        report_path = out_dir / "gui_task_chain_report.json"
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
