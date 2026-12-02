"""在可见 GUI 中验证待标注页的清单采集控制；使用 mock 夹具。"""

from __future__ import annotations

import argparse
import atexit
import hashlib
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402


def _process(app, count: int = 10) -> None:
    for _ in range(count):
        app.processEvents()
        time.sleep(0.02)


def _wait_worker(page, app) -> None:
    worker = page.checklist_worker
    if worker is None:
        raise RuntimeError("点击采集后没有创建 worker")
    deadline = time.monotonic() + 60
    while worker.isRunning():
        if time.monotonic() > deadline:
            raise TimeoutError("清单采集 worker 超过 60 秒")
        app.processEvents()
        time.sleep(0.03)
    _process(app)


def main() -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="验证 GUI 清单采集与只读预检等待/重试；不连接真实游戏")
    parser.add_argument("--out-dir", default="data/reports/iteration104_gui_preflight_retry")
    args = parser.parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    if (out_dir / "experience.db").exists():
        out_dir = out_dir / f"run_{time.time_ns()}"
        out_dir.mkdir(parents=True, exist_ok=True)

    import cv2
    from types import SimpleNamespace
    from unittest.mock import patch
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    import astralpilot.capture.window as window_module
    from mockgame.env import MockHSREnv
    from scripts import audit_real_coverage, capture_real_checklist, capture_real_frame, verify_real_preflight
    from astralpilot.gui.app import create_app
    from astralpilot.gui.context import GuiContext
    from astralpilot.memory.experience import ExperienceStore

    env = MockHSREnv(seed=0, scenario="sandbox")
    env.reset()
    images = {}
    for label in ("login", "main_menu", "world"):
        env.force_screen(label)
        images[label] = env.render()
    original_capture = capture_real_frame.capture_window

    def fixture_capture(out_dir, label, note="", backend="auto", background=False):
        return capture_real_frame.save_capture(
            images[label], out_dir, label, note, source_kind="fixture",
        )

    capture_real_frame.capture_window = fixture_capture

    class FixtureWindowCapture:
        hwnd = 9876
        window = SimpleNamespace(title="fixture: 崩坏：星穹铁道", class_name="UnityWndClass")
        backend = "printwindow"

        def __init__(self, **kwargs):
            self.closed = False

        def open(self):
            return None

        def grab(self):
            return images["login"].copy()

        def close(self):
            self.closed = True

    capture_patcher = patch.object(window_module, "WindowCapture", FixtureWindowCapture)
    preflight_window = SimpleNamespace(
        hwnd=8765, title="fixture: 崩坏：星穹铁道", class_name="UnityWndClass",
        client_size=(1920, 1080), dpi_scale=1.0,
    )
    preflight_patchers = [
        patch.object(verify_real_preflight, "find_game_window", return_value=preflight_window),
        patch.object(verify_real_preflight, "WindowCapture", FixtureWindowCapture),
        patch.object(verify_real_preflight, "is_foreground", return_value=True),
        patch.object(verify_real_preflight, "is_iconic", return_value=False),
        patch.object(verify_real_preflight, "is_occluded", return_value=False),
    ]
    capture_patcher.start()
    for patcher in preflight_patchers:
        patcher.start()
    ctx = GuiContext()
    ctx.store.close()
    ctx.store = ExperienceStore(out_dir / "experience.db")
    ctx.cfg.set("engine.frame_dump_dir", str(out_dir / "frames"))
    app, window = create_app(ctx)
    window.resize(1360, 900)
    window.showNormal()
    window.raise_()
    window.activateWindow()
    window.switch_to_index(4)
    page = window.labeling
    page.checklist_out_dir = str(out_dir / "corpus")
    preflight_fixture = {
        "schema_version": 1,
        "source_kind": "fixture",
        "window_found": True,
        "capture_succeeded": True,
        "attempts": [{"window_found": False}, {"window_found": True}],
        "capture_attempts": [
            {"succeeded": False, "error_type": "RuntimeError", "error": "fixture grab failed"},
            {"succeeded": True, "width": 1920, "height": 1080},
        ],
        "elapsed_ms": 12.34,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    }
    preflight_fixture_path = out_dir / "real_preflight_report.json"
    preflight_fixture_path.write_text(
        json.dumps(preflight_fixture, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    older_fixture = dict(preflight_fixture)
    older_fixture.update({
        "window_found": False,
        "capture_succeeded": False,
        "elapsed_ms": 99.99,
        "error_type": "GameWindowNotFoundError",
        "error": "fixture: 未找到窗口",
    })
    older_dir = out_dir / "history"
    older_dir.mkdir(parents=True, exist_ok=True)
    older_fixture_path = older_dir / "real_preflight_report.json"
    older_fixture_path.write_text(
        json.dumps(older_fixture, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    now_ns = time.time_ns()
    os.utime(older_fixture_path, ns=(now_ns - 1_000_000_000, now_ns - 1_000_000_000))
    os.utime(preflight_fixture_path, ns=(now_ns, now_ns))
    cleanup_state = {"done": False}

    def cleanup() -> None:
        if cleanup_state["done"]:
            return
        cleanup_state["done"] = True
        capture_real_frame.capture_window = original_capture
        capture_patcher.stop()
        for patcher in reversed(preflight_patchers):
            patcher.stop()
        worker = page.checklist_worker
        if worker is not None and worker.isRunning():
            worker.wait(5000)
        preflight_worker = page.preflight_worker
        if preflight_worker is not None and preflight_worker.isRunning():
            preflight_worker.wait(5000)
        coverage_worker = page.coverage_worker
        if coverage_worker is not None and coverage_worker.isRunning():
            coverage_worker.wait(5000)
        window.close()
        app.quit()
        app.processEvents()
        ctx.store.close()

    atexit.register(cleanup)
    _process(app)
    if len(page._checklist_screens) != 6:
        raise RuntimeError("GUI 未加载 6 项采集清单")
    if page.btn_checklist_start.isEnabled():
        raise RuntimeError("未检查前开始采集按钮不应可用")

    page.verticalScrollBar().setValue(0)
    QTest.mouseClick(page.btn_read_preflight_report, Qt.LeftButton)
    _process(app)
    if page.last_preflight_audit_path != preflight_fixture_path:
        raise RuntimeError("GUI 未读取最新只读预检报告")
    if page.last_preflight_audit_report != preflight_fixture:
        raise RuntimeError("GUI 预检报告内容与 fixture 不一致")
    if "窗口尝试=2｜抓帧尝试=2" not in page.checklist_preflight_report_hint.text():
        raise RuntimeError("GUI 预检报告尝试次数未显示")
    preflight_report_screenshot = out_dir / "checklist_preflight_report.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(preflight_report_screenshot)):
        raise RuntimeError("只读预检报告截图保存失败")
    preflight_history_count = page.preflight_report_history.count()
    if preflight_history_count < 2:
        raise RuntimeError("只读预检报告历史不足 2 条")
    if Path(page.preflight_report_history.item(0).data(Qt.UserRole)) != preflight_fixture_path:
        raise RuntimeError("最新只读预检报告未置顶")
    page._on_preflight_history_selected(page.preflight_report_history.item(1))
    _process(app)
    if page.last_preflight_audit_path != older_fixture_path:
        raise RuntimeError("点击旧只读预检报告未回读")
    if "窗口=未找到｜抓帧=失败" not in page.checklist_preflight_report_hint.text():
        raise RuntimeError("旧只读预检报告摘要不正确")
    if "总耗时=99.99ms" not in page.checklist_preflight_report_hint.text():
        raise RuntimeError("旧只读预检报告耗时未显示")
    preflight_history_screenshot = out_dir / "checklist_preflight_history.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(preflight_history_screenshot)):
        raise RuntimeError("只读预检报告历史截图保存失败")

    QTest.mouseClick(page.btn_checklist_preflight, Qt.LeftButton)
    deadline = time.monotonic() + 30
    while page.preflight_worker is not None and page.preflight_worker.isRunning():
        if time.monotonic() > deadline:
            raise TimeoutError("采集前检查超过 30 秒")
        app.processEvents()
        time.sleep(0.03)
    _process(app)
    if not page._preflight_ok or page.preflight_report is None:
        raise RuntimeError(f"采集前检查未通过：{page.checklist_preflight_label.text()}")
    if page.preflight_report["input_controller_created"] or page.preflight_report["keyboard_mouse_input_sent"]:
        raise RuntimeError("采集前检查报告包含输入行为")
    if page.checklist_preview.pixmap() is None or page.checklist_preview.pixmap().isNull():
        raise RuntimeError("采集前检查通过但预览为空")
    if not page.btn_checklist_start.isEnabled():
        raise RuntimeError("采集前检查通过后开始按钮仍不可用")
    page.verticalScrollBar().setValue(0)
    _process(app)
    preflight_screenshot = out_dir / "checklist_preflight.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(preflight_screenshot)):
        raise RuntimeError("采集前检查截图保存失败")

    QTest.mouseClick(page.btn_checklist_start, Qt.LeftButton)
    _process(app)
    if not page._checklist_active or page._checklist_index != 0:
        raise RuntimeError("开始采集后状态不正确")
    page.verticalScrollBar().setValue(0)
    _process(app)
    started_screenshot = out_dir / "checklist_started.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(started_screenshot)):
        raise RuntimeError("开始状态截图保存失败")

    QTest.mouseClick(page.btn_checklist_capture, Qt.LeftButton)
    _wait_worker(page, app)
    if page._checklist_index != 0 or page._checklist_results[0]["status"] != "captured":
        raise RuntimeError("首次采集后未进入待确认状态")
    if page._checklist_results[0].get("confirmed") is not False:
        raise RuntimeError("首次采集不应自动确认")
    first_path = Path(page._checklist_results[0]["path"])
    if not first_path.is_file():
        raise RuntimeError("首次采集文件不存在")
    if page.checklist_preview.pixmap() is None or page.checklist_preview.pixmap().isNull():
        raise RuntimeError("首次采集后最近画面预览未渲染")
    preview_label = page.checklist_preview_path.text()
    if not page.btn_checklist_retake.isEnabled() or not page.btn_checklist_confirm.isEnabled():
        raise RuntimeError("首次采集后重采或确认按钮不可用")
    if page.btn_checklist_capture.isEnabled() or page.btn_checklist_skip.isEnabled():
        raise RuntimeError("待确认画面不应允许继续采集或跳过")
    QTest.mouseClick(page.btn_checklist_retake, Qt.LeftButton)
    _process(app)
    if page._checklist_index != 0 or page._checklist_results:
        raise RuntimeError("重新采集后未回退到上一项")
    if first_path.exists():
        raise RuntimeError("重新采集后旧画面仍在有效目录")
    if not page._checklist_discarded or not Path(page._checklist_discarded[0]["discarded_path"]).is_file():
        raise RuntimeError("重新采集后旧画面未移到 discarded")
    page.verticalScrollBar().setValue(0)
    _process(app)
    retake_screenshot = out_dir / "checklist_retake.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(retake_screenshot)):
        raise RuntimeError("重新采集状态截图保存失败")
    QTest.mouseClick(page.btn_checklist_capture, Qt.LeftButton)
    _wait_worker(page, app)
    if page._checklist_index != 0 or page._checklist_results[0]["status"] != "captured":
        raise RuntimeError("回退后重新采集未进入待确认状态")
    QTest.mouseClick(page.btn_checklist_confirm, Qt.LeftButton)
    _process(app)
    if page._checklist_index != 1 or not page._checklist_results[0].get("confirmed"):
        raise RuntimeError("确认登录画面后未推进清单")

    QTest.mouseClick(page.btn_checklist_skip, Qt.LeftButton)
    _process(app)
    if page._checklist_index != 2 or page._checklist_results[1]["status"] != "skipped":
        raise RuntimeError("跳过操作未推进清单")

    QTest.mouseClick(page.btn_checklist_capture, Qt.LeftButton)
    _wait_worker(page, app)
    if page._checklist_index != 2 or page._checklist_results[2]["status"] != "captured":
        raise RuntimeError("第二次采集未进入待确认状态")
    if not page.btn_checklist_confirm.isEnabled():
        raise RuntimeError("第二次采集后确认按钮不可用")
    page.verticalScrollBar().setValue(0)
    _process(app)
    pending_screenshot = out_dir / "checklist_confirm_pending.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(pending_screenshot)):
        raise RuntimeError("待确认状态截图保存失败")
    QTest.mouseClick(page.btn_checklist_confirm, Qt.LeftButton)
    _process(app)
    if page._checklist_index != 3 or not page._checklist_results[2].get("confirmed"):
        raise RuntimeError("确认大世界画面后未推进清单")
    page.verticalScrollBar().setValue(0)
    _process(app)
    active_screenshot = out_dir / "checklist_after_capture.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(active_screenshot)):
        raise RuntimeError("采集后截图保存失败")

    QTest.mouseClick(page.btn_checklist_stop, Qt.LeftButton)
    _process(app)
    report_path = out_dir / "corpus" / "checklist_report.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if report["captured"] != 2 or report["skipped"] != 1 or report["errors"] != 0:
        raise RuntimeError(f"GUI 清单报告统计异常：{report}")
    if report.get("confirmed") != 2 or report.get("unconfirmed") != 0:
        raise RuntimeError(f"GUI 清单确认统计异常：confirmed={report.get('confirmed')} unconfirmed={report.get('unconfirmed')}")
    if not all(item.get("confirmed") for item in report["results"] if item.get("status") == "captured"):
        raise RuntimeError("GUI 清单包含未确认的 captured 记录")
    if not report.get("preflight_checked") or not report.get("preflight"):
        raise RuntimeError("GUI 清单报告缺少采集前检查证据")
    if report["input_controller_created"] or report["keyboard_mouse_input_sent"]:
        raise RuntimeError("GUI 清单报告包含输入设备操作")
    coverage = audit_real_coverage.audit_manifest_coverage(
        [out_dir / "corpus"], checklist_reports=[report_path],
    )
    if coverage["confirmed_gui_records"] != 2 or coverage["unconfirmed_gui_records"] != 0:
        raise RuntimeError(f"覆盖审计未读取 GUI 确认记录：{coverage}")
    if coverage["real_non_battle_unique_frames"] != 0 or coverage["excluded"]["fixture"] != 2:
        raise RuntimeError(f"fixture 被错误计入真实覆盖：{coverage}")
    if coverage["error_count"] != 0:
        raise RuntimeError(f"GUI 报告与 manifest 联动异常：{coverage['errors']}")
    coverage_path = out_dir / "coverage_audit.json"
    capture_real_checklist.write_report(coverage_path, coverage)
    if page.coverage_worker is None:
        raise RuntimeError("停止采集后未自动启动覆盖摘要审计")
    deadline = time.monotonic() + 30
    while page.coverage_worker is not None and page.coverage_worker.isRunning():
        if time.monotonic() > deadline:
            raise TimeoutError("覆盖摘要审计超过 30 秒")
        app.processEvents()
        time.sleep(0.03)
    _process(app)
    if page.coverage_report is None:
        raise RuntimeError(f"覆盖摘要未生成：{page.checklist_coverage_label.text()}")
    if page.coverage_report["confirmed_gui_records"] != 2:
        raise RuntimeError("覆盖摘要未读取已确认记录")
    if page.coverage_report["real_non_battle_unique_frames"] != 0:
        raise RuntimeError("覆盖摘要将 fixture 计入真实语料")
    coverage_text = page.checklist_coverage_label.text()
    for target_name in ("登录界面", "主菜单", "大世界非战斗画面", "大地图", "每日实训", "邮件列表"):
        if target_name not in coverage_text:
            raise RuntimeError(f"覆盖摘要缺少目标：{target_name}")
    if "真实覆盖 0/6" not in coverage_text or "夹具 2" not in coverage_text or "已确认 2" not in coverage_text:
        raise RuntimeError(f"覆盖摘要统计异常：{coverage_text}")
    page.verticalScrollBar().setValue(0)
    _process(app)
    coverage_screenshot = out_dir / "checklist_coverage_summary.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(coverage_screenshot)):
        raise RuntimeError("覆盖摘要截图保存失败")
    if not page.btn_checklist_export_coverage.isEnabled():
        raise RuntimeError("覆盖审计成功后导出按钮不可用")
    QTest.mouseClick(page.btn_checklist_export_coverage, Qt.LeftButton)
    _process(app)
    export_report = page.last_coverage_export_report
    if export_report is None:
        raise RuntimeError(f"覆盖摘要导出失败：{page.checklist_coverage_export_hint.text()}")
    exported_path = Path(export_report["out"])
    if not exported_path.is_file():
        raise RuntimeError(f"覆盖摘要导出文件不存在：{exported_path}")
    if json.loads(exported_path.read_text(encoding="utf-8")) != page.coverage_report:
        raise RuntimeError("覆盖摘要导出内容与当前审计报告不一致")
    if export_report["bytes"] != exported_path.stat().st_size:
        raise RuntimeError("覆盖摘要导出字节数不匹配")
    if export_report["sha256"] != hashlib.sha256(exported_path.read_bytes()).hexdigest():
        raise RuntimeError("覆盖摘要导出 SHA-256 不匹配")
    page.verticalScrollBar().setValue(0)
    _process(app)
    coverage_export_screenshot = out_dir / "checklist_coverage_export.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(coverage_export_screenshot)):
        raise RuntimeError("覆盖摘要导出截图保存失败")
    if page.checklist_coverage_history.count() != 1:
        raise RuntimeError("首次导出后覆盖摘要历史数量异常")
    QTest.mouseClick(page.btn_checklist_export_coverage, Qt.LeftButton)
    _process(app)
    latest_export = page.last_coverage_export_report
    if latest_export is None or Path(latest_export["out"]) == Path(export_report["out"]):
        raise RuntimeError("第二次覆盖摘要导出未生成新证据文件")
    if page.checklist_coverage_history.count() != 2:
        raise RuntimeError("第二次导出后覆盖摘要历史数量异常")
    history_item = page.checklist_coverage_history.item(0)
    if Path(history_item.data(Qt.UserRole)) != Path(latest_export["out"]):
        raise RuntimeError("覆盖摘要历史未按最新记录排序")
    page._on_coverage_history_selected(history_item)
    _process(app)
    if page.coverage_history_report != page.coverage_report:
        raise RuntimeError("覆盖摘要历史回读内容与当前审计报告不一致")
    if latest_export["sha256"] not in page.checklist_coverage_history_hint.text():
        raise RuntimeError("覆盖摘要历史回读缺少 SHA-256")
    page.verticalScrollBar().setValue(0)
    _process(app)
    coverage_history_screenshot = out_dir / "checklist_coverage_history.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(coverage_history_screenshot)):
        raise RuntimeError("覆盖摘要历史截图保存失败")
    coverage_history_count = page.checklist_coverage_history.count()
    if not page.btn_checklist_enqueue.isEnabled():
        raise RuntimeError("停止采集后加入待标注按钮不可用")
    queue_dir = page.ctx.unknown_frames_dir()
    candidates = [
        item for item in page._checklist_results
        if item.get("status") == "captured" and item.get("confirmed")
    ]
    if len(candidates) != 2:
        raise RuntimeError(f"入队前完整性候选数异常：{len(candidates)}")
    tampered_source = Path(candidates[1]["path"])
    original_source_bytes = tampered_source.read_bytes()
    tampered_source.write_bytes(original_source_bytes + b"tampered")
    QTest.mouseClick(page.btn_checklist_enqueue, Qt.LeftButton)
    _process(app)
    if list(queue_dir.glob("checklist_*.png")) or ctx.store.label_stats()["total"] != 0:
        raise RuntimeError("入队前完整性失败时仍复制了画面或写入记录")
    if "入队前完整性校验失败" not in page.checklist_enqueue_hint.text():
        raise RuntimeError("入队前完整性失败原因未显示")
    page.verticalScrollBar().setValue(0)
    _process(app)
    enqueue_integrity_screenshot = out_dir / "checklist_enqueue_integrity_rejected.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(enqueue_integrity_screenshot)):
        raise RuntimeError("入队前完整性拒绝截图保存失败")
    tampered_source.write_bytes(original_source_bytes)
    original_add_label = ctx.store.add_label
    rollback_state = {"failed": False}

    def fail_once(record):
        if not rollback_state["failed"]:
            rollback_state["failed"] = True
            raise RuntimeError("fixture database unavailable")
        return original_add_label(record)

    with patch.object(ctx.store, "add_label", fail_once):
        QTest.mouseClick(page.btn_checklist_enqueue, Qt.LeftButton)
        _process(app)
    if not rollback_state["failed"]:
        raise RuntimeError("可见脚本未触发数据库失败")
    if list(queue_dir.glob("checklist_*.png")) or ctx.store.label_stats()["total"] != 0:
        raise RuntimeError("数据库失败后队列文件或记录未回滚")
    if "当前项已回滚" not in page.checklist_enqueue_hint.text():
        raise RuntimeError("数据库失败后未显示回滚结果")
    page.verticalScrollBar().setValue(0)
    _process(app)
    rollback_screenshot = out_dir / "checklist_enqueue_rollback.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(rollback_screenshot)):
        raise RuntimeError("入队失败回滚截图保存失败")

    original_read = capture_real_frame.read_verified_capture
    race_state = {"tampered": False}

    def read_then_tamper(*args, **kwargs):
        source, data = original_read(*args, **kwargs)
        if not race_state["tampered"]:
            source.write_bytes(data + b"post-validation-tamper")
            race_state["tampered"] = True
        return source, data

    with patch.object(capture_real_frame, "read_verified_capture", read_then_tamper):
        QTest.mouseClick(page.btn_checklist_enqueue, Qt.LeftButton)
        _process(app)
    if not race_state["tampered"]:
        raise RuntimeError("可见脚本未触发校验后篡改竞态")
    queued_files = sorted(queue_dir.glob("checklist_*.png"))
    for item in candidates:
        target = queue_dir / f"checklist_{item['sha256'][:16]}.png"
        if hashlib.sha256(target.read_bytes()).hexdigest() != item["sha256"]:
            raise RuntimeError("队列文件不是校验时读取的原始字节")
    if len(queued_files) != 2:
        raise RuntimeError(f"加入待标注文件数异常：{len(queued_files)}")
    for frame in queued_files:
        if not frame.with_suffix(".json").is_file():
            raise RuntimeError(f"待标注画面缺少 sidecar：{frame}")
    stats = ctx.store.label_stats()
    if stats["total"] != 2 or stats["per_kind"].get("rejected") != 2 or stats["pending"] != 0:
        raise RuntimeError(f"待标注记录统计异常：{stats}")
    if page.thumbs.count() != 2:
        raise RuntimeError("待标注页未刷新采集画面")
    page.verticalScrollBar().setValue(0)
    _process(app)
    enqueued_screenshot = out_dir / "checklist_enqueued.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(enqueued_screenshot)):
        raise RuntimeError("加入待标注后的截图保存失败")

    ordinary = queue_dir / "ordinary_fixture.png"
    rejected = queue_dir / "reject_fixture.png"
    if not cv2.imwrite(str(ordinary), images["login"]):
        raise RuntimeError("普通画面夹具写入失败")
    if not cv2.imwrite(str(rejected), images["world"]):
        raise RuntimeError("拒识画面夹具写入失败")
    rejected.with_suffix(".json").write_text(
        json.dumps({"primary": "world", "candidate_labels": ["world"],
                    "gate": "识别门禁拒绝：fixture"}, ensure_ascii=False),
        encoding="utf-8",
    )
    page.refresh()
    if page.thumbs.count() != 4:
        raise RuntimeError("加入普通/拒识夹具后总数不是 4")
    filter_counts = {}
    for source, expected in (("checklist", 2), ("rejected", 1), ("ordinary", 1), ("all", 4)):
        page.source_filter.setCurrentIndex(page.source_filter.findData(source))
        _process(app)
        filter_counts[source] = page.thumbs.count()
        if page.thumbs.count() != expected:
            raise RuntimeError(f"来源筛选 {source} 数量异常：{page.thumbs.count()}")
        if source == "checklist":
            page.verticalScrollBar().setValue(0)
            _process(app)
            filtered_screenshot = out_dir / "checklist_source_filter.png"
            if not app.primaryScreen().grabWindow(window.winId()).save(str(filtered_screenshot)):
                raise RuntimeError("来源筛选截图保存失败")

    page._on_select(page.thumbs.item(0))
    page._save()
    _process(app)
    if len(page._saved_frames) != 1:
        raise RuntimeError("可见 GUI 未保存人工标注")
    page.hide_saved.setChecked(True)
    _process(app)
    hide_saved_count = page.thumbs.count()
    if hide_saved_count != 3:
        raise RuntimeError(f"隐藏已保存画面数量异常：{hide_saved_count}")
    page.verticalScrollBar().setValue(0)
    _process(app)
    hide_saved_screenshot = out_dir / "checklist_hide_saved.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(hide_saved_screenshot)):
        raise RuntimeError("隐藏已保存画面截图保存失败")
    page.hide_saved.setChecked(False)
    _process(app)
    if page.thumbs.count() != 4:
        raise RuntimeError("关闭隐藏已保存后未恢复全部画面")
    human_stats = ctx.store.label_stats()
    if human_stats["per_kind"].get("human") != 1 or human_stats["pending"] != 1:
        raise RuntimeError(f"人工标注统计异常：{human_stats}")
    completed_index = page._checklist_index
    discarded_count = len(page._checklist_discarded)

    window.close()
    app.processEvents()
    ctx.store = ExperienceStore(out_dir / "experience.db")
    app, window = create_app(ctx)
    window.resize(1360, 900)
    window.showNormal()
    window.raise_()
    window.activateWindow()
    window.switch_to_index(4)
    page = window.labeling
    page.hide_saved.setChecked(True)
    _process(app)
    restart_hide_saved_count = page.thumbs.count()
    if restart_hide_saved_count != 3:
        raise RuntimeError(f"重启后隐藏已保存画面数量异常：{restart_hide_saved_count}")
    page.verticalScrollBar().setValue(0)
    _process(app)
    restart_screenshot = out_dir / "checklist_hide_saved_restart.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(restart_screenshot)):
        raise RuntimeError("重启后隐藏已保存画面截图保存失败")

    payload = {
        "total": report["total"],
        "captured": report["captured"],
        "confirmed": report["confirmed"],
        "unconfirmed": report["unconfirmed"],
        "skipped": report["skipped"],
        "errors": report["errors"],
        "current_index": completed_index,
        "preview_rendered": True,
        "preview_label": preview_label,
        "preflight_report_viewed": True,
        "preflight_report_path": str(preflight_fixture_path),
        "preflight_report_screenshot": str(preflight_report_screenshot),
        "preflight_history_count": preflight_history_count,
        "preflight_history_selected_path": str(older_fixture_path),
        "preflight_history_screenshot": str(preflight_history_screenshot),
        "preflight_verified": True,
        "preflight_wait_seconds": report.get("preflight", {}).get("wait_seconds"),
        "preflight_interval_seconds": report.get("preflight", {}).get("interval_seconds"),
        "preflight_capture_attempt_limit": report.get("preflight", {}).get("capture_attempt_limit"),
        "preflight_report": report.get("preflight"),
        "preflight_screenshot": str(preflight_screenshot),
        "retake_verified": True,
        "discarded_count": discarded_count,
        "enqueued": len(queued_files),
        "enqueue_integrity_rejected": True,
        "enqueue_integrity_screenshot": str(enqueue_integrity_screenshot),
        "atomic_copy_verified": True,
        "post_validation_tamper": True,
        "enqueue_rollback_verified": True,
        "rollback_screenshot": str(rollback_screenshot),
        "label_kind": "rejected",
        "pending_human_labels": human_stats["pending"],
        "hide_saved_count": hide_saved_count,
        "restart_hide_saved_count": restart_hide_saved_count,
        "queue_dir": str(queue_dir),
        "source_filter_counts": filter_counts,
        "report_path": str(report_path),
        "started_screenshot": str(started_screenshot),
        "retake_screenshot": str(retake_screenshot),
        "pending_confirmation_screenshot": str(pending_screenshot),
        "active_screenshot": str(active_screenshot),
        "coverage_audit_path": str(coverage_path),
        "coverage_auto_refreshed": True,
        "coverage_summary_screenshot": str(coverage_screenshot),
        "coverage_summary_text": coverage_text,
        "coverage_export_path": export_report["out"],
        "coverage_export_bytes": export_report["bytes"],
        "coverage_export_sha256": export_report["sha256"],
        "coverage_export_screenshot": str(coverage_export_screenshot),
        "coverage_history_count": coverage_history_count,
        "coverage_history_selected_path": latest_export["out"],
        "coverage_history_selected_sha256": latest_export["sha256"],
        "coverage_history_screenshot": str(coverage_history_screenshot),
        "coverage_confirmed_gui_records": coverage["confirmed_gui_records"],
        "coverage_real_non_battle_unique_frames": coverage["real_non_battle_unique_frames"],
        "coverage_fixture_excluded": coverage["excluded"]["fixture"],
        "enqueued_screenshot": str(enqueued_screenshot),
        "filtered_screenshot": str(filtered_screenshot),
        "hide_saved_screenshot": str(hide_saved_screenshot),
        "restart_screenshot": str(restart_screenshot),
        "real_game_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
        "note": "采集图片均为 mockgame fixture，不计入真实游戏语料",
    }
    (out_dir / "gui_checklist_report.json").write_text(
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
