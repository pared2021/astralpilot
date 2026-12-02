"""在可见 GUI 中验证一次 mock 单步闭环；不连接真实游戏。"""

from __future__ import annotations

import argparse
import atexit
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()


def main() -> int:
    parser = argparse.ArgumentParser(description="验证 GUI mock 单步执行")
    parser.add_argument("--out-dir", default="data/reports/iteration55_mock_step")
    parser.add_argument("--scenario", default="daily")
    parser.add_argument("--task", default="daily", choices=["daily", "main_story", "chest", "farming"])
    parser.add_argument("--steps", type=int, default=1)
    parser.add_argument("--stop-after", type=int, default=0)
    args = parser.parse_args()
    if not 0 <= args.stop_after <= args.steps:
        parser.error("--stop-after 必须在 0..steps 之间")
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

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
            raise RuntimeError("验证脚本只允许 mock 模式")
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
    page.mock_step_out_dir = str(out_dir)
    page.step_count_spin.setValue(args.steps)
    for task_id, editor in page.editors.items():
        editor.check.setChecked(task_id == args.task)
    cleanup_state = {"done": False}

    def cleanup() -> None:
        if cleanup_state["done"]:
            return
        cleanup_state["done"] = True
        worker = page.step_worker
        if worker is not None and worker.isRunning():
            worker.request_stop()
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

    QTest.mouseClick(page.btn_step, Qt.LeftButton)
    stop_clicked = False
    deadline = time.monotonic() + 180
    while page.step_worker is not None and page.step_worker.isRunning():
        if time.monotonic() > deadline:
            raise TimeoutError("mock 单步超过 180 秒")
        if (args.stop_after and not stop_clicked
                and len(page._step_history_items) >= args.stop_after):
            QTest.mouseClick(page.btn_stop, Qt.LeftButton)
            stop_clicked = True
        app.processEvents()
        time.sleep(0.05)
    for _ in range(10):
        app.processEvents()
        time.sleep(0.02)

    report = page.last_step_report
    if report is None:
        raise RuntimeError(f"mock 单步未生成报告：{page.step_summary.text()}")
    if report["mode"] != "mock" or report["controller_backend"] != "mock":
        raise RuntimeError(f"单步后端不是 mock：{report}")
    if not report["capture_backend"].startswith("synthetic"):
        raise RuntimeError(f"截图源不是 synthetic：{report['capture_backend']}")
    history = report.get("history") or []
    if report["steps_executed"] != len(history) or not history:
        raise RuntimeError(f"连续单步历史数量异常：{report}")
    if report["after"]["step_index"] - report["before"]["step_index"] != len(history):
        raise RuntimeError(f"环境步数与执行历史不一致：{report}")
    if report["stop_reason"] == "requested_steps" and len(history) != args.steps:
        raise RuntimeError(f"连续单步未执行请求步数：{report}")
    if args.stop_after and (
        report["stop_reason"] != "user_stopped" or len(history) != args.stop_after
    ):
        raise RuntimeError(f"连续单步停止结果异常：{report}")
    if report["mock_input_count"] != len(history):
        raise RuntimeError("MockController 输入次数与历史不一致")
    for index, item in enumerate(history, start=1):
        if item["step"] != index or not item["record"]["ok"]:
            raise RuntimeError(f"连续单步第 {index} 步异常：{item}")
        if index > 1 and item["before"] != history[index - 2]["after"]:
            raise RuntimeError(f"连续单步第 {index} 步前后状态不连续")
    history_path = Path(report["history_path"])
    saved_history = json.loads(history_path.read_text(encoding="utf-8"))
    if saved_history["history"] != history:
        raise RuntimeError("持久化历史与本次运行历史不一致")
    if report["history_sha256"] != hashlib.sha256(history_path.read_bytes()).hexdigest():
        raise RuntimeError("持久化历史 SHA-256 不匹配")
    evidence = report.get("evidence") or {}
    if not evidence.get("templates") or evidence.get("nn") is None:
        raise RuntimeError(f"单步缺少模板或 NN 证据：{evidence}")
    if evidence["fusion"]["screen_id"] != report["record"]["screen_id"]:
        raise RuntimeError("融合证据与单步记录界面不一致")
    if report["real_game_connected"] or report["real_controller_created"]:
        raise RuntimeError("mock 单步报告包含真实游戏连接")
    if report["keyboard_mouse_input_sent_to_game"]:
        raise RuntimeError("mock 单步报告包含真实游戏输入")
    if report["pseudo_label_created"] or report["label_count_after"] != report["label_count_before"]:
        raise RuntimeError(f"mock 单步不得生成伪标签：{report}")
    if ctx.store.label_stats()["total"] != 0:
        raise RuntimeError("mock 单步不得写入待标注记录")
    if page.step_before.pixmap() is None or page.step_after.pixmap() is None:
        raise RuntimeError("执行前后预览为空")

    window.raise_()
    window.activateWindow()
    app.processEvents()
    pixmap = app.primaryScreen().grabWindow(window.winId())
    screenshot = out_dir / "mock_step_success.png"
    if not pixmap.save(str(screenshot)):
        raise RuntimeError("任务页截图保存失败")
    history_y = page.step_history.mapTo(page.body, QPoint(0, 0)).y()
    page.verticalScrollBar().setValue(max(0, history_y - 30))
    for _ in range(10):
        app.processEvents()
        time.sleep(0.02)
    history_screenshot = out_dir / "mock_step_history.png"
    history_pixmap = app.primaryScreen().grabWindow(window.winId())
    if not history_pixmap.save(str(history_screenshot)):
        raise RuntimeError("逐步历史截图保存失败")

    evidence_y = page.step_evidence.mapTo(page.body, QPoint(0, 0)).y()
    page.verticalScrollBar().setValue(max(0, evidence_y - 30))
    for _ in range(10):
        app.processEvents()
        time.sleep(0.02)
    evidence_screenshot = out_dir / "mock_step_evidence.png"
    evidence_pixmap = app.primaryScreen().grabWindow(window.winId())
    if not evidence_pixmap.save(str(evidence_screenshot)):
        raise RuntimeError("感知证据截图保存失败")

    page._refresh_history_files()
    history_name = history_path.name
    page.history_files_combo.setCurrentText(history_name)
    QTest.mouseClick(page.btn_load_history, Qt.LeftButton)
    for _ in range(10):
        app.processEvents()
        time.sleep(0.02)
    if page.last_step_report is None or page.last_step_report.get("run_id") != saved_history["run_id"]:
        raise RuntimeError("历史浏览器未加载持久化记录")
    if page.step_history.rowCount() != len(history):
        raise RuntimeError("历史浏览器行数与持久化历史不一致")
    browser_y = page.history_files_combo.mapTo(page.body, QPoint(0, 0)).y()
    page.verticalScrollBar().setValue(max(0, browser_y - 30))
    for _ in range(10):
        app.processEvents()
        time.sleep(0.02)
    browser_screenshot = out_dir / "mock_step_history_browser.png"
    browser_pixmap = app.primaryScreen().grabWindow(window.winId())
    if not browser_pixmap.save(str(browser_screenshot)):
        raise RuntimeError("历史浏览器截图保存失败")

    page.step_history.setCurrentCell(1, 0)
    for _ in range(10):
        app.processEvents()
        time.sleep(0.02)
    selected_evidence = json.loads(page.step_evidence.toPlainText())
    if "记录步骤 2" not in page.step_summary.text():
        raise RuntimeError("历史行选择未更新单步摘要")
    if selected_evidence.get("frame_seq") != history[1]["evidence"]["frame_seq"]:
        raise RuntimeError("历史行选择未更新单步证据")
    step_frames = [Path(item["frame_path"]) for item in history if item.get("frame_path")]
    if len(step_frames) != len(history):
        raise RuntimeError(f"单步帧数量异常：{len(step_frames)}")
    selected_frame = Path(history[1]["frame_path"])
    next_frame = Path(history[2]["frame_path"])
    if hashlib.sha256(selected_frame.read_bytes()).hexdigest() != history[1]["frame_sha256"]:
        raise RuntimeError("选中单步帧 SHA-256 不匹配")
    if page.step_before.pixmap() is None or page.step_after.pixmap() is None:
        raise RuntimeError("选中单步前后帧预览为空")
    if str(selected_frame) not in page.step_frame_path.text():
        raise RuntimeError("详情页未显示选中单步帧路径")
    detail_y = page.step_summary.mapTo(page.body, QPoint(0, 0)).y()
    page.verticalScrollBar().setValue(max(0, detail_y - 30))
    for _ in range(10):
        app.processEvents()
        time.sleep(0.02)
    detail_screenshot = out_dir / "mock_step_history_detail.png"
    detail_pixmap = app.primaryScreen().grabWindow(window.winId())
    if not detail_pixmap.save(str(detail_screenshot)):
        raise RuntimeError("单步历史详情截图保存失败")

    payload = {
        "scenario": args.scenario,
        "task": args.task,
        "summary": page.step_summary.text(),
        "status": page.status_label.text(),
        "before_preview_rendered": page.step_before.pixmap() is not None,
        "after_preview_rendered": page.step_after.pixmap() is not None,
        "steps_requested": report["steps_requested"],
        "steps_executed": report["steps_executed"],
        "stop_reason": report["stop_reason"],
        "stop_after": args.stop_after,
        "stop_clicked": stop_clicked,
        "history_path": report["history_path"],
        "history_sha256": report["history_sha256"],
        "history_summary": [
            {
                "step": item["step"],
                "subgoal": item["subgoal"],
                "transition": f"{item['before']['screen_id']}#{item['before']['step_index']}->"
                              f"{item['after']['screen_id']}#{item['after']['step_index']}",
                "action": item["record"]["action"],
                "ok": item["record"]["ok"],
            }
            for item in history
        ],
        "evidence_counts": {
            "templates": len(report["evidence"]["templates"]),
            "ocr": len(report["evidence"]["ocr"]),
            "nn_labels": len(report["evidence"]["nn"]["labels"]),
        },
        "screenshot": str(screenshot),
        "history_screenshot": str(history_screenshot),
        "evidence_screenshot": str(evidence_screenshot),
        "history_browser": {
            "file": history_name,
            "loaded_run_id": page.last_step_report["run_id"],
            "rows": page.step_history.rowCount(),
            "status": page.history_browser_status.text(),
            "screenshot": str(browser_screenshot),
            "selected_step": page.step_history.currentRow() + 1,
            "detail_summary": page.step_summary.text(),
            "detail_frame_seq": selected_evidence.get("frame_seq"),
            "step_frame_count": len(step_frames),
            "selected_frame": str(selected_frame),
            "selected_frame_sha256": history[1]["frame_sha256"],
            "next_frame": str(next_frame),
            "before_preview_rendered": page.step_before.pixmap() is not None,
            "after_preview_rendered": page.step_after.pixmap() is not None,
            "detail_screenshot": str(detail_screenshot),
        },
        "database": str(db_path),
        "store_stats": ctx.store.stats(),
        "report": report,
    }
    (out_dir / "report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    print(f"[verify] screenshot={screenshot}")

    cleanup()
    atexit.unregister(cleanup)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
