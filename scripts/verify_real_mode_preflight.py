"""在可见 GUI 中验证真实模式只读预检；不创建输入控制器。"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()


def main() -> int:
    parser = argparse.ArgumentParser(description="验证 GUI 真实模式只读预检")
    parser.add_argument("--out-dir", default="data/reports/iteration105_task_preflight_config")
    parser.add_argument("--expect", choices=["auto", "success", "failure"], default="auto")
    parser.add_argument("--fixture-image", default="", help="使用本地图片模拟只读捕获，明确标记为非真实游戏")
    parser.add_argument("--send-to-diagnostic", action="store_true", help="预检成功后送入离线识别诊断")
    parser.add_argument("--expect-gate", choices=["auto", "pass", "reject"], default="auto")
    parser.add_argument("--enqueue-rejection", action="store_true", help="将被拒绝帧加入隔离标注队列")
    parser.add_argument("--save-human-label", action="store_true", help="在隔离队列保存一条人工标注")
    parser.add_argument("--verify-experience-labels", action="store_true", help="验证经验页待消费标注列表")
    parser.add_argument("--verify-experience-detail", action="store_true", help="验证经验页单条标注详情")
    parser.add_argument("--verify-experience-export", action="store_true", help="验证经验页 JSONL 导出")
    args = parser.parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from astralpilot.gui.app import create_app
    from astralpilot.gui.context import GuiContext

    ctx = GuiContext()
    ctx.mode = "mock"
    if args.enqueue_rejection:
        from astralpilot.memory.experience import ExperienceStore

        ctx.store.close()
        ctx.store = ExperienceStore(out_dir / f"labels_{time.time_ns()}.db")
        ctx.unknown_frames_dir = lambda: out_dir / "unknown"
    app, window = create_app(ctx)
    window.resize(1360, 900)
    window.showNormal()
    window.raise_()
    window.activateWindow()
    window.switch_to_index(1)
    page = window.tasks
    page.mode_combo.setCurrentIndex(1)
    for _ in range(10):
        app.processEvents()
        time.sleep(0.02)

    capture_patcher = None
    preflight_patchers = []
    capture_source = "real_window"
    if args.fixture_image:
        import cv2
        from types import SimpleNamespace
        from unittest.mock import patch

        import astralpilot.capture.window as window_module
        from scripts import verify_real_preflight

        fixture_path = Path(args.fixture_image).resolve()
        fixture_image = cv2.imread(str(fixture_path))
        if fixture_image is None:
            raise ValueError(f"夹具图片无法读取: {fixture_path}")

        class FixtureCapture:
            hwnd = 9876
            window = SimpleNamespace(title="fixture: 崩坏：星穹铁道", class_name="UnityWndClass")
            backend = "printwindow"

            def __init__(self, **kwargs):
                self.closed = False

            def open(self):
                return None

            def grab(self):
                return fixture_image.copy()

            def close(self):
                self.closed = True

        preflight_window = SimpleNamespace(
            hwnd=9876, title="fixture: 崩坏：星穹铁道", class_name="UnityWndClass",
            client_size=(1920, 1080), dpi_scale=1.0,
        )
        capture_patcher = patch.object(window_module, "WindowCapture", FixtureCapture)
        preflight_patchers = [
            patch.object(verify_real_preflight, "find_game_window", return_value=preflight_window),
            patch.object(verify_real_preflight, "WindowCapture", FixtureCapture),
            patch.object(verify_real_preflight, "is_foreground", return_value=True),
            patch.object(verify_real_preflight, "is_iconic", return_value=False),
            patch.object(verify_real_preflight, "is_occluded", return_value=False),
        ]
        capture_patcher.start()
        for patcher in preflight_patchers:
            patcher.start()
        capture_source = f"fixture:{fixture_path}"

    QTest.mouseClick(page.btn_preflight, Qt.LeftButton)
    deadline = time.monotonic() + 20
    while page.preflight_worker is not None and page.preflight_worker.isRunning():
        if time.monotonic() > deadline:
            raise TimeoutError("只读预检超过 20 秒")
        app.processEvents()
        time.sleep(0.05)
    for _ in range(10):
        app.processEvents()
        time.sleep(0.02)

    if page.worker is not None or ctx.stack is not None or ctx.engine is not None:
        raise RuntimeError("只读预检不得创建任务 worker 或引擎栈")
    outcome = "success" if page._preflight_ok else "failure"
    if args.expect != "auto" and args.expect != outcome:
        raise RuntimeError(f"预期 {args.expect}，实际 {outcome}：{page.preflight_label.text()}")
    if outcome == "success":
        if page.preflight_report is None:
            raise RuntimeError("预检成功但缺少报告")
        report = page.preflight_report
        if report["input_controller_created"] or report["keyboard_mouse_input_sent"]:
            raise RuntimeError("预检报告包含输入行为")
        if report.get("wait_seconds") != ctx.cfg.get("game.preflight_wait_seconds"):
            raise RuntimeError("任务页预检未透传等待时间")
        if report.get("interval_seconds") != ctx.cfg.get("game.preflight_interval_seconds"):
            raise RuntimeError("任务页预检未透传轮询间隔")
        if report.get("capture_attempt_limit") != ctx.cfg.get("game.preflight_capture_attempts"):
            raise RuntimeError("任务页预检未透传抓帧次数")
        preview = page.preflight_preview.pixmap()
        if preview is None or preview.isNull():
            raise RuntimeError("预检成功但截图预览为空")
        if not preview.save(str(out_dir / "preflight_preview.png")):
            raise RuntimeError("预检预览图保存失败")
    else:
        if "运行前检查失败" not in page.preflight_label.text():
            raise RuntimeError(f"预检失败状态不完整：{page.preflight_label.text()}")
        report = {"error": page.preflight_label.text()}

    window.raise_()
    window.activateWindow()
    app.processEvents()
    pixmap = app.primaryScreen().grabWindow(window.winId())
    if pixmap.width() < 1000 or pixmap.height() < 700:
        raise RuntimeError("任务页截图尺寸异常")
    screenshot = out_dir / f"preflight_{outcome}.png"
    if not pixmap.save(str(screenshot)):
        raise RuntimeError("任务页截图保存失败")

    diagnostic_result = None
    if args.send_to_diagnostic:
        if outcome != "success":
            raise RuntimeError("只有预检成功才能送入识别诊断")
        QTest.mouseClick(page.btn_send_diagnostic, Qt.LeftButton)
        diagnostic = window.diagnostic
        deadline = time.monotonic() + 180
        while diagnostic.worker is not None and diagnostic.worker.isRunning():
            if time.monotonic() > deadline:
                raise TimeoutError("离线识别超过 180 秒")
            app.processEvents()
            time.sleep(0.05)
        for _ in range(10):
            app.processEvents()
            time.sleep(0.02)
        if diagnostic.last_result is None:
            raise RuntimeError(f"预检帧未生成诊断结果：{diagnostic.status_label.text()}")
        diagnostic_result = {
            "primary": diagnostic.last_result["primary"],
            "confidence": diagnostic.last_result["confidence"],
            "known": diagnostic.last_result["known"],
            "wall_ms": diagnostic.last_result["wall_ms"],
            "nn": diagnostic.last_result.get("nn"),
            "model": diagnostic.last_result.get("model"),
            "decision": diagnostic.last_result.get("decision"),
            "input_controller_created": diagnostic.last_result["input_controller_created"],
            "game_window_connected": diagnostic.last_result["game_window_connected"],
        }
        window.raise_()
        window.activateWindow()
        app.processEvents()
        diagnostic_pixmap = app.primaryScreen().grabWindow(window.winId())
        if not diagnostic_pixmap.save(str(out_dir / "diagnostic_result.png")):
            raise RuntimeError("诊断结果截图保存失败")
        gate_outcome = "pass" if page._diagnostic_gate_ok else "reject"
        if args.expect_gate != "auto" and args.expect_gate != gate_outcome:
            raise RuntimeError(
                f"预期检查 {args.expect_gate}，实际 {gate_outcome}：{page.diagnostic_gate_label.text()}"
            )
        window.switchTo(page)
        for _ in range(10):
            app.processEvents()
            time.sleep(0.02)
        gate_pixmap = app.primaryScreen().grabWindow(window.winId())
        if not gate_pixmap.save(str(out_dir / "diagnostic_gate.png")):
            raise RuntimeError("识别检查截图保存失败")

    labeling_queue = None
    if args.enqueue_rejection:
        if page._diagnostic_gate_ok:
            raise RuntimeError("只有被拒绝帧才能加入标注队列")
        QTest.mouseClick(page.btn_enqueue_rejection, Qt.LeftButton)
        for _ in range(10):
            app.processEvents()
            time.sleep(0.02)
        if not page._rejection_queued:
            raise RuntimeError(f"拒识帧入队失败：{page.status_label.text()}")
        queue_dir = ctx.unknown_frames_dir()
        images = sorted(queue_dir.glob("reject_*.png"))
        if len(images) != 1:
            raise RuntimeError(f"隔离队列图片数量异常：{len(images)}")
        sidecar = json.loads(images[0].with_suffix(".json").read_text(encoding="utf-8"))
        labeling = window.labeling
        if labeling.thumbs.count() != 1:
            raise RuntimeError("标注页缩略图数量异常")
        labeling._on_select(labeling.thumbs.item(0))
        for _ in range(10):
            app.processEvents()
            time.sleep(0.02)
        labeling_queue = {
            "dir": str(queue_dir),
            "frame": str(images[0]),
            "sidecar": str(images[0].with_suffix(".json")),
            "candidate_labels": sidecar["candidate_labels"],
            "source_sha256": sidecar["source_sha256"],
            "label_stats": ctx.store.label_stats(),
            "status": page.status_label.text(),
            "selected_screen": labeling.screen_combo.currentText(),
            "evidence": labeling.evidence_label.text(),
        }
        labeling_pixmap = app.primaryScreen().grabWindow(window.winId())
        if not labeling_pixmap.save(str(out_dir / "labeling_queue.png")):
            raise RuntimeError("标注队列截图保存失败")

    human_label = None
    experience_result = None
    experience_detail = None
    experience_export = None
    if args.save_human_label:
        if labeling_queue is None:
            raise RuntimeError("保存人工标注前必须先入队")
        QTest.mouseClick(labeling.btn_save, Qt.LeftButton)
        for _ in range(10):
            app.processEvents()
            time.sleep(0.02)
        pending = ctx.store.pending_labels()
        human = [dict(row) for row in pending if row["kind"] == "human"]
        if len(human) != 1 or human[0]["screen_id"] != "battle":
            raise RuntimeError(f"人工标注记录异常：{human}")
        meta = json.loads(human[0]["meta"])
        if meta["rejection"]["nn"]["ood_score"] != 0.4862:
            raise RuntimeError("人工标注缺少拒识证据")
        if labeling._current != images[0] or labeling.big._img is None:
            raise RuntimeError("保存后未保持当前帧预览")
        if labeling.btn_save.isEnabled() or labeling.btn_save.text() != "已保存":
            raise RuntimeError("保存后按钮未保持已保存状态")
        human_label = {
            "id": human[0]["id"],
            "screen_id": human[0]["screen_id"],
            "kind": human[0]["kind"],
            "pending": ctx.store.label_stats()["pending"],
            "total": ctx.store.label_stats()["total"],
            "save_hint": labeling.save_hint.text(),
            "current_frame": str(labeling._current),
            "preview_rendered": labeling.big._img is not None,
            "save_button_enabled": labeling.btn_save.isEnabled(),
            "save_button_text": labeling.btn_save.text(),
        }
        saved_pixmap = app.primaryScreen().grabWindow(window.winId())
        if not saved_pixmap.save(str(out_dir / "labeling_saved.png")):
            raise RuntimeError("人工标注保存截图失败")

    if args.verify_experience_labels:
        if human_label is None:
            raise RuntimeError("验证经验页前必须先保存人工标注")
        experience = window.experience
        window.switchTo(experience)
        experience.refresh()
        for _ in range(10):
            app.processEvents()
            time.sleep(0.02)
        if experience.pending_table.rowCount() != 1:
            raise RuntimeError(f"经验页待消费行数异常：{experience.pending_table.rowCount()}")
        row = [experience.pending_table.item(0, c).text() for c in range(7)]
        if row[1] != "人工" or row[2] != "battle" or row[3] != "battle":
            raise RuntimeError(f"经验页人工标注内容异常：{row}")
        if "AI 熟悉=False" not in row[5] or "陌生度=0.4862" not in row[5]:
            raise RuntimeError(f"经验页缺少拒识证据：{row[5]}")
        experience.pending_kind_combo.setCurrentIndex(experience.pending_kind_combo.findData("human"))
        if experience.pending_table.rowCount() != 1:
            raise RuntimeError("human 筛选后行数异常")
        experience.pending_screen_combo.setCurrentText("phone_menu")
        if experience.pending_table.rowCount() != 0:
            raise RuntimeError("界面筛选未排除 battle 标注")
        experience.pending_screen_combo.setCurrentText("全部界面")
        experience.pending_kind_combo.setCurrentIndex(experience.pending_kind_combo.findData("all"))
        window.raise_()
        window.activateWindow()
        app.processEvents()
        experience_pixmap = app.primaryScreen().grabWindow(window.winId())
        if not experience_pixmap.save(str(out_dir / "experience_pending_labels.png")):
            raise RuntimeError("经验页截图保存失败")
        experience_result = {
            "rows": [row],
            "summary": experience.pending_summary.text(),
            "kind_filter": experience.pending_kind_combo.currentData(),
            "screen_filter": experience.pending_screen_combo.currentText(),
            "human_filter_rows": 1,
            "phone_menu_filter_rows": 0,
            "screenshot": str(out_dir / "experience_pending_labels.png"),
        }

        if args.verify_experience_detail:
            experience.pending_table.selectRow(0)
            for _ in range(10):
                app.processEvents()
                time.sleep(0.02)
            preview = experience.detail_preview.pixmap()
            if preview is None or preview.isNull():
                raise RuntimeError("经验页详情帧预览为空")
            meta = json.loads(experience.detail_meta.toPlainText())
            if meta["rejection"]["nn"]["ood_score"] != 0.4862:
                raise RuntimeError("经验页详情缺少拒识证据")
            if "reject_" not in experience.detail_path.text():
                raise RuntimeError("经验页详情缺少来源帧路径")
            window.raise_()
            window.activateWindow()
            app.processEvents()
            detail_pixmap = app.primaryScreen().grabWindow(window.winId())
            if not detail_pixmap.save(str(out_dir / "experience_label_detail.png")):
                raise RuntimeError("经验页详情截图保存失败")
            experience_detail = {
                "selected_id": row[0],
                "frame_path": experience.detail_path.text(),
                "preview_rendered": True,
                "preview_size": [preview.width(), preview.height()],
                "ood_score": meta["rejection"]["nn"]["ood_score"],
                "source_sha256": meta["rejection"]["source_sha256"],
                "screenshot": str(out_dir / "experience_label_detail.png"),
            }

    if args.verify_experience_export:
        if experience_result is None:
            raise RuntimeError("验证导出前必须先启用经验页列表验证")
        experience = window.experience
        export_path = out_dir / "pending_labels.jsonl"
        export_report = experience._export_pending(export_path)
        if export_report is None or export_report["written"] != 1:
            raise RuntimeError(f"经验页导出结果异常：{export_report}")
        records = [json.loads(line) for line in export_path.read_text(encoding="utf-8").splitlines()]
        if len(records) != 1 or records[0]["kind"] != "human" or records[0]["screen_id"] != "battle":
            raise RuntimeError(f"经验页导出记录异常：{records}")
        if records[0]["meta"]["rejection"]["nn"]["ood_score"] != 0.4862:
            raise RuntimeError("经验页导出缺少拒识证据")
        if records[0]["frame_sha256"] != records[0]["meta"]["rejection"]["source_sha256"]:
            raise RuntimeError("导出帧哈希与拒识来源哈希不一致")
        if export_report["consumed"] or ctx.store.label_stats()["pending"] != 1:
            raise RuntimeError("导出不得消费待标注记录")
        window.raise_()
        window.activateWindow()
        app.processEvents()
        export_pixmap = app.primaryScreen().grabWindow(window.winId())
        if not export_pixmap.save(str(out_dir / "experience_export.png")):
            raise RuntimeError("经验页导出截图保存失败")
        experience_export = {
            "out": export_report["out"],
            "written": export_report["written"],
            "label_ids": export_report["label_ids"],
            "missing_frames": export_report["missing_frames"],
            "out_sha256": export_report["out_sha256"],
            "frame_sha256": records[0]["frame_sha256"],
            "consumed": export_report["consumed"],
            "pending": ctx.store.label_stats()["pending"],
            "hint": experience.export_hint.text(),
            "screenshot": str(out_dir / "experience_export.png"),
        }

    if "backend" not in report or "input_controller_created" not in report:
        raise RuntimeError("顶层 report 被覆盖或缺少只读预检字段")

    payload = {
        "expected_outcome": args.expect,
        "actual_outcome": outcome,
        "capture_source": capture_source,
        "real_game_connected": capture_source == "real_window" and outcome == "success",
        "preview_rendered": outcome == "success",
        "preflight_ok": page._preflight_ok,
        "engine_worker_created": False,
        "engine_stack_created": False,
        "controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
        "status": page.status_label.text(),
        "label": page.preflight_label.text(),
        "preflight_wait_seconds": report.get("wait_seconds"),
        "preflight_interval_seconds": report.get("interval_seconds"),
        "preflight_capture_attempt_limit": report.get("capture_attempt_limit"),
        "report": report,
        "diagnostic_result": diagnostic_result,
        "diagnostic_gate": {
            "passed": page._diagnostic_gate_ok,
            "label": page.diagnostic_gate_label.text(),
            "nn_evidence": page.nn_evidence_label.text(),
        },
        "labeling_queue": labeling_queue,
        "human_label": human_label,
        "experience_labels": experience_result,
        "experience_detail": experience_detail,
        "experience_export": experience_export,
    }
    (out_dir / "report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    print(f"[verify] screenshot={screenshot}")
    if capture_patcher is not None:
        capture_patcher.stop()
    for patcher in reversed(preflight_patchers):
        patcher.stop()
    window.close()
    app.quit()
    app.processEvents()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
