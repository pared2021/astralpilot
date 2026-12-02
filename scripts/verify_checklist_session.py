"""在可见 GUI 中验证清单会话持久化与文件完整性；使用 mockgame 夹具。"""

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


def _process(app, count: int = 10) -> None:
    for _ in range(count):
        app.processEvents()
        time.sleep(0.02)


def _wait_worker(worker, app, label: str, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while worker is not None and worker.isRunning():
        if time.monotonic() > deadline:
            raise TimeoutError(f"{label}超过 {timeout:.0f} 秒")
        app.processEvents()
        time.sleep(0.03)
    _process(app)


def main() -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="验证 GUI 会话恢复、确认前完整性与损坏隔离；不连接真实游戏")
    parser.add_argument("--out-dir", default="data/reports/iteration95_confirm_integrity")
    args = parser.parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    if (out_dir / "experience.db").exists():
        out_dir = out_dir / f"run_{time.time_ns()}"
        out_dir.mkdir(parents=True, exist_ok=True)

    from types import SimpleNamespace
    from unittest.mock import patch

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    import astralpilot.capture.window as window_module
    from mockgame.env import MockHSREnv
    from scripts import capture_real_frame
    from astralpilot.gui.app import create_app
    from astralpilot.gui.context import GuiContext
    from astralpilot.gui.pages import labeling as labeling_module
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
        hwnd = 8765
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
    capture_patcher.start()
    corpus = out_dir / "corpus"
    original_resolve = labeling_module.resolve

    def isolated_resolve(value):
        return corpus if value == "data/real_frames/checklist" else original_resolve(value)

    labeling_module.resolve = isolated_resolve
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
    cleanup_state = {"done": False}

    def cleanup() -> None:
        if cleanup_state["done"]:
            return
        cleanup_state["done"] = True
        capture_real_frame.capture_window = original_capture
        capture_patcher.stop()
        labeling_module.resolve = original_resolve
        for worker in (page.preflight_worker, page.checklist_worker, page.coverage_worker):
            if worker is not None and worker.isRunning():
                worker.wait(5000)
        window.close()
        app.quit()
        app.processEvents()
        store.close()

    store = ctx.store
    atexit.register(cleanup)
    _process(app)

    QTest.mouseClick(page.btn_checklist_preflight, Qt.LeftButton)
    _wait_worker(page.preflight_worker, app, "首次采集前检查")
    if not page._preflight_ok:
        raise RuntimeError(f"首次采集前检查失败：{page.checklist_preflight_label.text()}")
    QTest.mouseClick(page.btn_checklist_start, Qt.LeftButton)
    _process(app)

    QTest.mouseClick(page.btn_checklist_capture, Qt.LeftButton)
    _wait_worker(page.checklist_worker, app, "首次采集")
    QTest.mouseClick(page.btn_checklist_retake, Qt.LeftButton)
    _process(app)
    if len(page._checklist_discarded) != 1:
        raise RuntimeError("重采后 discarded 记录未生成")

    QTest.mouseClick(page.btn_checklist_capture, Qt.LeftButton)
    _wait_worker(page.checklist_worker, app, "重采后采集")
    QTest.mouseClick(page.btn_checklist_confirm, Qt.LeftButton)
    _process(app)
    QTest.mouseClick(page.btn_checklist_skip, Qt.LeftButton)
    _process(app)
    QTest.mouseClick(page.btn_checklist_capture, Qt.LeftButton)
    _wait_worker(page.checklist_worker, app, "大世界采集")
    if page._checklist_index != 2 or page._checklist_results[-1].get("confirmed") is not False:
        raise RuntimeError("重启前未处于待确认状态")
    session_path = corpus / labeling_module.CHECKLIST_SESSION_NAME
    if not session_path.is_file():
        raise RuntimeError("采集会话文件未写入")
    page.verticalScrollBar().setValue(0)
    _process(app)
    before_restart = out_dir / "session_before_restart.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(before_restart)):
        raise RuntimeError("重启前截图保存失败")

    window.close()
    app.processEvents()
    store.close()
    store = ExperienceStore(out_dir / "experience.db")
    ctx.store = store
    app, window = create_app(ctx)
    window.resize(1360, 900)
    window.showNormal()
    window.raise_()
    window.activateWindow()
    window.switch_to_index(4)
    page = window.labeling
    _process(app)

    if not page._checklist_active or page._checklist_index != 2:
        raise RuntimeError("重启后采集进度未恢复")
    if [item["status"] for item in page._checklist_results] != ["captured", "skipped", "captured"]:
        raise RuntimeError("重启后确认/跳过结果未恢复")
    if len(page._checklist_discarded) != 1:
        raise RuntimeError("重启后 discarded 记录未恢复")
    restored_discarded_count = len(page._checklist_discarded)
    if page._preflight_ok or page.preflight_report is not None:
        raise RuntimeError("重启后错误复用了旧预检许可")
    if page.btn_checklist_capture.isEnabled() or page.btn_checklist_confirm.isEnabled():
        raise RuntimeError("重启后未重新预检就允许继续采集")
    if not page.btn_checklist_preflight.isEnabled():
        raise RuntimeError("重启后无法重新进行采集前检查")
    page.verticalScrollBar().setValue(0)
    _process(app)
    restored_screenshot = out_dir / "session_restored.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(restored_screenshot)):
        raise RuntimeError("恢复后截图保存失败")

    QTest.mouseClick(page.btn_checklist_preflight, Qt.LeftButton)
    _wait_worker(page.preflight_worker, app, "重启后采集前检查")
    if not page._preflight_ok or not page.btn_checklist_confirm.isEnabled():
        raise RuntimeError("重新预检后确认按钮仍不可用")
    pending_name = Path(page._checklist_results[-1]["path"]).name
    if pending_name not in page.checklist_preview_path.text():
        raise RuntimeError("重新预检后待确认画面预览被替换")
    page.verticalScrollBar().setValue(0)
    _process(app)
    preflight_resumed_screenshot = out_dir / "session_preflight_resumed.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(preflight_resumed_screenshot)):
        raise RuntimeError("重新预检后截图保存失败")

    pending_path = Path(page._checklist_results[-1]["path"])
    pending_path.write_bytes(pending_path.read_bytes() + b"tampered")
    QTest.mouseClick(page.btn_checklist_confirm, Qt.LeftButton)
    _process(app)
    if (
        page._checklist_index != 2 or page._checklist_results[-1].get("confirmed")
        or not page._checklist_results[-1].get("integrity_error")
    ):
        raise RuntimeError("篡改待确认帧后仍允许确认")
    page.verticalScrollBar().setValue(0)
    _process(app)
    confirm_integrity_screenshot = out_dir / "session_confirm_integrity_rejected.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(confirm_integrity_screenshot)):
        raise RuntimeError("确认前完整性拒绝截图保存失败")

    QTest.mouseClick(page.btn_checklist_retake, Qt.LeftButton)
    _process(app)
    if len(page._checklist_results) != 2 or page._checklist_discarded[-1]["action"] != "integrity_failed_discarded":
        raise RuntimeError("篡改待确认帧未能安全重采")
    QTest.mouseClick(page.btn_checklist_capture, Qt.LeftButton)
    _wait_worker(page.checklist_worker, app, "完整性失败后重采")
    QTest.mouseClick(page.btn_checklist_confirm, Qt.LeftButton)
    _process(app)
    if page._checklist_index != 3 or not page._checklist_results[-1].get("confirmed"):
        raise RuntimeError("完整性失败后未能重采并继续确认")
    page.verticalScrollBar().setValue(0)
    _process(app)
    resumed_screenshot = out_dir / "session_resumed.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(resumed_screenshot)):
        raise RuntimeError("继续采集截图保存失败")

    session = json.loads(session_path.read_text(encoding="utf-8"))
    original_session_bytes = session_path.read_bytes()
    resumed_index = page._checklist_index
    restored_statuses = [item["status"] for item in page._checklist_results]
    discarded_restored = restored_discarded_count
    discarded_path = Path(session["discarded"][0]["discarded_path"])
    discarded_path.write_bytes(discarded_path.read_bytes() + b"tampered")
    window.close()
    app.processEvents()
    store.close()
    store = ExperienceStore(out_dir / "experience.db")
    ctx.store = store
    app, window = create_app(ctx)
    window.resize(1360, 900)
    window.showNormal()
    window.raise_()
    window.activateWindow()
    window.switch_to_index(4)
    page = window.labeling
    _process(app)
    integrity_error = page.checklist_session_hint.text()
    if page._checklist_active or "进度读取失败" not in integrity_error or "SHA-256" not in integrity_error:
        raise RuntimeError(f"篡改 discarded 文件后未拒绝恢复：{integrity_error}")
    quarantine_path = page.checklist_quarantine_path
    if (
        quarantine_path is None or not quarantine_path.is_file()
        or session_path.exists() or quarantine_path.read_bytes() != original_session_bytes
    ):
        raise RuntimeError("损坏会话未完整隔离或原文件被覆盖")
    page.verticalScrollBar().setValue(0)
    _process(app)
    integrity_screenshot = out_dir / "session_integrity_rejected.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(integrity_screenshot)):
        raise RuntimeError("完整性拒绝截图保存失败")

    QTest.mouseClick(page.btn_checklist_preflight, Qt.LeftButton)
    _wait_worker(page.preflight_worker, app, "隔离后采集前检查")
    if not page._preflight_ok or not page.btn_checklist_start.isEnabled():
        raise RuntimeError("隔离后未允许明确新建会话")
    QTest.mouseClick(page.btn_checklist_start, Qt.LeftButton)
    _process(app)
    if not page._checklist_active or not session_path.is_file():
        raise RuntimeError("隔离后未能新建会话")
    if quarantine_path.read_bytes() != original_session_bytes:
        raise RuntimeError("新建会话覆盖了隔离原文件")
    page.verticalScrollBar().setValue(0)
    _process(app)
    new_session_screenshot = out_dir / "session_new_after_quarantine.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(new_session_screenshot)):
        raise RuntimeError("新建会话截图保存失败")

    payload = {
        "session_path": str(session_path),
        "session_active": session["active"],
        "restored_index": 2,
        "resumed_index": resumed_index,
        "restored_statuses": restored_statuses,
        "discarded_restored": discarded_restored,
        "preflight_required_after_restart": True,
        "resume_after_preflight": True,
        "before_restart_screenshot": str(before_restart),
        "restored_screenshot": str(restored_screenshot),
        "preflight_resumed_screenshot": str(preflight_resumed_screenshot),
        "resumed_screenshot": str(resumed_screenshot),
        "pending_preview_preserved": True,
        "confirm_integrity_rejected": True,
        "invalid_pending_retaken": True,
        "confirm_integrity_screenshot": str(confirm_integrity_screenshot),
        "integrity_rejected": True,
        "integrity_error": integrity_error,
        "tampered_discarded_path": str(discarded_path),
        "integrity_screenshot": str(integrity_screenshot),
        "quarantined_session_path": str(quarantine_path),
        "quarantine_preserved_bytes": True,
        "new_session_started": True,
        "new_session_screenshot": str(new_session_screenshot),
        "real_game_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
        "note": "画面与标注均为 mockgame 夹具，不计入真实游戏语料",
    }
    (out_dir / "checklist_session_report.json").write_text(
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
