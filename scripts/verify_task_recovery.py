"""在可见 GUI 中验证任务失败恢复卡与练习模式重试。"""

from __future__ import annotations

import argparse
import atexit
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()


def _wait_for_worker(page, app, timeout: float = 180.0) -> None:
    worker = page.worker
    if worker is None:
        raise RuntimeError("点击开始后没有创建 EngineWorker")
    deadline = time.monotonic() + timeout
    while worker.isRunning():
        if time.monotonic() > deadline:
            raise TimeoutError("练习任务超过 180 秒")
        app.processEvents()
        time.sleep(0.05)
    worker.wait(5000)
    for _ in range(10):
        app.processEvents()
        time.sleep(0.02)


def main() -> int:
    parser = argparse.ArgumentParser(description="验证 GUI 任务失败恢复卡")
    parser.add_argument("--out-dir", default="data/reports/iteration71_task_recovery")
    parser.add_argument("--scenario", default="sandbox",
                        choices=["sandbox", "daily", "main_story", "chest", "farming", "stress"])
    parser.add_argument("--task", default="daily",
                        choices=["daily", "main_story", "chest", "farming"])
    parser.add_argument("--max-steps", type=int, default=1)
    args = parser.parse_args()
    if args.max_steps < 1:
        parser.error("--max-steps 必须大于 0")
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    from PySide6.QtCore import QPoint, Qt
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
            raise RuntimeError("恢复卡验证只允许练习模式")
        env = ctx.ensure_mock_env(scenario)
        stack = build_stack(env=env, overrides={"learning.db_path": str(db_path)})
        ctx.stack = stack
        ctx.mode = "mock"
        return stack

    ctx.ensure_stack = isolated_mock_stack
    app, window = create_app(ctx)
    window.resize(1360, 900)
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
        if worker is not None and worker.isRunning():
            worker.abort_chain()
            worker.wait(5000)
        window.close()
        app.quit()
        app.processEvents()
        if ctx.stack is not None:
            ctx.stack["experience"].close()
            ctx.stack["capture"].close()
            ctx.stack["controller"].close()

    atexit.register(cleanup)
    for _ in range(10):
        app.processEvents()
        time.sleep(0.02)

    QTest.mouseClick(page.btn_start, Qt.LeftButton)
    _wait_for_worker(page, app)
    progress = page.last_progress
    progress_status = getattr(getattr(progress, "status", None), "value", None)
    if progress_status != "failed":
        raise RuntimeError(f"有限步数练习未按预期失败：status={progress_status}, message={progress}")
    if not page.recovery_card.isVisible():
        raise RuntimeError("任务失败后恢复卡未显示")
    if not page.recovery_reason.text():
        raise RuntimeError("恢复卡没有失败原因")
    if page.recovery_preview.pixmap() is None or page.recovery_preview.pixmap().isNull():
        raise RuntimeError("恢复卡没有渲染练习画面")
    if not page.btn_retry.isEnabled():
        raise RuntimeError("练习模式恢复卡的重试按钮不可用")
    failure_reason = page.recovery_reason.text()
    failure_status = page.status_label.text()

    window.raise_()
    window.activateWindow()
    card_y = page.recovery_card.mapTo(page.body, QPoint(0, 0)).y()
    page.verticalScrollBar().setValue(max(0, card_y - 20))
    for _ in range(10):
        app.processEvents()
        time.sleep(0.02)
    screenshot = out_dir / "task_recovery_card.png"
    pixmap = app.primaryScreen().grabWindow(window.winId())
    if not pixmap.save(str(screenshot)):
        raise RuntimeError("恢复卡截图保存失败")

    first_worker = page.worker
    QTest.mouseClick(page.btn_retry, Qt.LeftButton)
    for _ in range(6):
        app.processEvents()
        time.sleep(0.02)
    retry_worker = page.worker
    if retry_worker is first_worker or retry_worker is None or not retry_worker.isRunning():
        raise RuntimeError("点击重新练习后没有创建新的 worker")
    if page.recovery_card.isVisible():
        raise RuntimeError("重试开始后旧恢复卡仍显示")
    _wait_for_worker(page, app)
    if not page.recovery_card.isVisible():
        raise RuntimeError("重试再次失败后恢复卡未恢复")
    retry_failure_reason = page.recovery_reason.text()

    QTest.mouseClick(page.btn_dismiss_recovery, Qt.LeftButton)
    for _ in range(6):
        app.processEvents()
        time.sleep(0.02)
    if page.recovery_card.isVisible():
        raise RuntimeError("点击收起后恢复卡仍显示")

    stack = ctx.stack or {}
    controller = stack.get("controller")
    capture = stack.get("capture")
    if not isinstance(controller, MockController) or not isinstance(capture, SyntheticCapture):
        raise RuntimeError("验证过程出现非 mock 控制器或非合成截图源")
    payload = {
        "scenario": args.scenario,
        "task": args.task,
        "max_steps": args.max_steps,
        "first_status": progress_status,
        "failure_status": failure_status,
        "failure_reason": failure_reason,
        "retry_failure_reason": retry_failure_reason,
        "recovery_card_visible": True,
        "preview_rendered": True,
        "retry_created_new_worker": True,
        "retry_failure_card_restored": True,
        "dismiss_hidden": True,
        "controller_backend": controller.name,
        "capture_backend": capture.name,
        "real_game_connected": False,
        "keyboard_mouse_input_sent_to_game": False,
        "screenshot": str(screenshot),
        "screenshot_bytes": screenshot.stat().st_size,
    }
    (out_dir / "recovery_report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        import traceback

        traceback.print_exc()
        raise SystemExit(1)
