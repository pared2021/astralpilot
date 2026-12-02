from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pytest  # noqa: E402

pytest.importorskip("PySide6", reason="GUI extra is not installed")
pytest.importorskip("qfluentwidgets", reason="GUI extra is not installed")

from PySide6.QtCore import QObject, Qt, Signal  # noqa: E402
from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QDialog  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from astralpilot.core.config import Config  # noqa: E402
from astralpilot.core.logger import Ev, EventBus  # noqa: E402
from astralpilot.gui import workers as workers_module  # noqa: E402
from astralpilot.gui.app import _register_cjk_fonts  # noqa: E402
from astralpilot.gui.bridge import BusBridge  # noqa: E402
from astralpilot.gui.pages import model as model_module
from astralpilot.gui.pages import tasks as tasks_module
from astralpilot.gui.workers import EngineWorker, RealModePreflightWorker  # noqa: E402


class FakeEngineWorker(QObject):
    message = Signal(str)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, ctx, mode: str, scenario: str, task_ids, max_steps: int, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.mode = mode
        self.scenario = scenario
        self.task_ids = list(task_ids)
        self.max_steps = max_steps
        self.running = False
        self.aborted = False

    def start(self) -> None:
        self.running = True
        self.message.emit("正在构建引擎栈…")

    def isRunning(self) -> bool:
        return self.running

    def abort_chain(self) -> None:
        self.aborted = True

    def finish(self) -> None:
        self.running = False
        self.finished.emit()


class FakePreflightWorker(QObject):
    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self, cfg, parent=None, *, wait_seconds=0.0,
        interval_seconds=0.5, capture_attempt_limit=1,
    ) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.wait_seconds = wait_seconds
        self.interval_seconds = interval_seconds
        self.capture_attempt_limit = capture_attempt_limit
        self.running = False

    def start(self) -> None:
        self.running = True

    def isRunning(self) -> bool:
        return self.running


class FakeMockStepWorker(QObject):
    done = Signal(dict)
    step_done = Signal(dict)
    failed = Signal(str)

    def __init__(self, ctx, scenario, task_id="daily", mode="mock", out_dir=None,
                 steps=1, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.scenario = scenario
        self.task_id = task_id
        self.mode = mode
        self.out_dir = out_dir
        self.steps = steps
        self.running = False
        self.stop_requested = False

    def request_stop(self):
        self.stop_requested = True

    def start(self):
        self.running = True

    def isRunning(self):
        return self.running


class FakeModelInfoWorker(QObject):
    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.running = False

    def start(self) -> None:
        self.running = True

    def isRunning(self) -> bool:
        return self.running


class FakeIterationWorker(QObject):
    message = Signal(str)
    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.running = False

    def start(self) -> None:
        self.running = True

    def isRunning(self) -> bool:
        return self.running


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _register_cjk_fonts()
    app.setFont(QFont("Microsoft YaHei", 10))
    yield app
    app.processEvents()


def _reject_diagnostic_gate(page) -> None:
    page._diagnostic_pending = True
    page._on_preflight_diagnostic_done({
        "image_path": page.preflight_report["path"],
        "primary": "battle",
        "confidence": 1.0,
        "known": True,
        "nn": {
            "labels": {"unknown": 0.68, "phone_menu": 0.62, "battle": 0.05},
            "known": False,
            "ood_score": 0.4862,
            "model_version": "onnx:uinet",
        },
        "model": {"backend": "onnx", "device": "cpu"},
    })


@pytest.fixture
def task_page(qapp, monkeypatch):
    bus = EventBus()
    bridge = BusBridge()
    bridge.subscribe_all(bus)
    engine = Mock()
    ctx = SimpleNamespace(cfg=Config(), mode="mock", engine=engine)
    monkeypatch.setattr(tasks_module, "EngineWorker", FakeEngineWorker)
    monkeypatch.setattr(tasks_module, "MockStepWorker", FakeMockStepWorker)
    monkeypatch.setattr(tasks_module, "RealModePreflightWorker", FakePreflightWorker)
    page = tasks_module.TasksPage(ctx, bridge)
    page.resize(1100, 760)
    page.show()
    qapp.processEvents()
    yield page, bus, ctx, engine, qapp
    worker = page.worker
    if worker is not None and worker.isRunning():
        worker.finish()
    if page.preflight_worker is not None:
        page.preflight_worker.running = False
    if page.step_worker is not None:
        page.step_worker.running = False
    bridge.unsubscribe_all()
    page.close()
    page.deleteLater()
    qapp.processEvents()


def _process(app: QApplication) -> None:
    for _ in range(4):
        app.processEvents()


def _preflight_report() -> dict:
    return {
        "path": "D:/xiix/data/reports/iteration24_real_perception_offline/1795490526241396900/before.png",
        "hwnd": 1234,
        "title": "崩坏：星穹铁道",
        "class_name": "UnityWndClass",
        "width": 1920,
        "height": 1080,
        "backend": "printwindow",
        "background": True,
        "elapsed_ms": 12.34,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    }


def _complete_preflight(page, app: QApplication) -> FakePreflightWorker:
    page.mode_combo.setCurrentIndex(1)
    QTest.mouseClick(page.btn_preflight, Qt.LeftButton)
    _process(app)
    worker = page.preflight_worker
    assert isinstance(worker, FakePreflightWorker)
    worker.running = False
    worker.done.emit(_preflight_report())
    _process(app)
    return worker


def _pass_diagnostic_gate(page) -> None:
    page._diagnostic_pending = True
    page._on_preflight_diagnostic_done({
        "image_path": page.preflight_report["path"],
        "primary": "battle",
        "confidence": 1.0,
        "known": True,
        "nn": {
            "labels": {"battle": 0.99, "world": 0.01},
            "known": True,
            "ood_score": 0.12,
            "model_version": "test-nn",
        },
        "model": {"backend": "onnx", "device": "cpu"},
    })


@pytest.fixture
def model_page(qapp, tmp_path, monkeypatch):
    improver = SimpleNamespace(
        pending_work=Mock(return_value={
            "pending_labels": 0,
            "min_required": 40,
            "ready": False,
            "experience_rows": 0,
            "q_rows": 0,
        }),
        run_iteration=Mock(side_effect=AssertionError("real iteration must not run")),
    )
    store = SimpleNamespace(model_versions=Mock(return_value=[]))
    ctx = SimpleNamespace(improver=improver, store=store)
    monkeypatch.setattr(model_module, "ModelInfoWorker", FakeModelInfoWorker)
    monkeypatch.setattr(model_module, "IterationWorker", FakeIterationWorker)
    monkeypatch.setattr(model_module, "resolve", lambda _: tmp_path / "labels.csv")
    page = model_module.ModelPage(ctx, BusBridge())
    page.resize(1100, 900)
    page.show()
    _process(qapp)
    yield page, ctx, qapp
    for worker in (page.info_worker, page.iter_worker):
        if worker is not None:
            worker.running = False
    page.close()
    _process(qapp)


def _mock_step_report() -> dict:
    frame = "D:/xiix/data/reports/iteration24_real_perception_offline/1795490526241396900/before.png"
    return {
        "run_id": "test-run",
        "history_path": "D:/xiix/data/reports/mock_step_run_test-run.json",
        "history_sha256": "abc123",
        "mode": "mock",
        "task_id": "daily",
        "subgoal": "回到主界面",
        "before": {"screen_id": "login", "step_index": 0, "progress": {}},
        "after": {"screen_id": "main_menu", "step_index": 1, "progress": {}},
        "before_frame": frame,
        "after_frame": frame,
        "record": {
            "screen_id": "login",
            "confidence": 0.99,
            "action": "click(960,540)",
            "ok": True,
        },
        "evidence": {
            "frame_seq": 7,
            "templates": [{"template_id": "login:btn_start", "score": 0.99}],
            "ocr": [{"text": "开始游戏", "score": 0.98}],
            "nn": {"labels": {"login": 0.97}, "ood_score": 0.12, "known": True},
            "fusion": {"screen_id": "login", "confidence": 0.99, "sources": {"nn": 0.97}},
        },
        "steps_requested": 1,
        "steps_executed": 1,
        "stop_reason": "requested_steps",
        "history": [{
            "step": 1,
            "engine_step": 0,
            "subgoal": "回到主界面",
            "before": {"screen_id": "login", "step_index": 0, "progress": {}},
            "after": {"screen_id": "main_menu", "step_index": 1, "progress": {}},
            "record": {
                "screen_id": "login",
                "confidence": 0.99,
                "action": "click(960,540)",
                "ok": True,
            },
            "evidence": {
                "frame_seq": 7,
                "nn": {"known": True, "ood_score": 0.12},
                "fusion": {"screen_id": "login", "confidence": 0.99},
            },
            "frame_path": frame,
            "frame_sha256": "frame123",
        }],
        "wall_ms": 12.34,
        "real_game_connected": False,
        "real_controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
    }


def test_mock_step_button_is_mock_only(task_page) -> None:
    page, _, ctx, _, app = task_page
    assert page.btn_step.isEnabled()

    page.mode_combo.setCurrentIndex(1)
    _process(app)
    assert not page.btn_step.isEnabled()

    page._run_mock_step()
    assert page.step_worker is None
    assert "仅允许练习" in page.status_label.text()

    errors = []
    worker = workers_module.MockStepWorker(ctx, "daily", mode="real")
    worker.failed.connect(errors.append)
    worker.run()
    assert errors == ["RuntimeError: 单步执行仅允许 mock 模式"]

    stopper = workers_module.MockStepWorker(ctx, "daily", steps=3)
    stopper.request_stop()
    assert stopper.stop_requested


def test_mock_step_worker_updates_visible_before_after(task_page) -> None:
    page, _, _, _, app = task_page
    QTest.mouseClick(page.btn_step, Qt.LeftButton)
    _process(app)
    worker = page.step_worker
    assert isinstance(worker, FakeMockStepWorker)
    assert worker.mode == "mock"
    assert not page.btn_step.isEnabled()
    assert page.btn_stop.isEnabled()

    progress_report = _mock_step_report()
    worker.step_done.emit(progress_report["history"][0])
    _process(app)
    assert page.step_history.rowCount() == 1
    assert "已执行 1 步" in page.status_label.text()

    worker.running = False
    worker.done.emit(progress_report)
    _process(app)

    assert page.last_step_report["mode"] == "mock"
    assert "login#0 -> main_menu#1" in page.step_summary.text()
    assert "未连接游戏" in page.step_summary.text()
    assert page.step_before.pixmap() is not None
    assert page.step_after.pixmap() is not None
    assert page.step_evidence.isReadOnly()
    evidence = json.loads(page.step_evidence.toPlainText())
    assert evidence["templates"][0]["template_id"] == "login:btn_start"
    assert evidence["ocr"][0]["text"] == "开始游戏"
    assert evidence["nn"]["ood_score"] == 0.12
    assert evidence["fusion"]["screen_id"] == "login"
    assert page.step_history.rowCount() == 1
    assert "mock_step_run_test-run.json" in page.step_history_path.text()
    assert "abc123" in page.step_history_path.text()
    assert page.step_history.item(0, 2).text() == "login#0 -> main_menu#1"
    assert page.step_history.item(0, 7).text() == "0.1200"
    assert page.btn_step.isEnabled()


def test_mock_step_count_and_history_render_each_step(task_page) -> None:
    page, _, _, _, app = task_page
    page.step_count_spin.setValue(3)
    QTest.mouseClick(page.btn_step, Qt.LeftButton)
    _process(app)
    worker = page.step_worker
    assert worker.steps == 3
    report = _mock_step_report()
    report["steps_requested"] = 3
    report["steps_executed"] = 2
    second = json.loads(json.dumps(report["history"][0]))
    second["step"] = 2
    second["engine_step"] = 1
    second["before"] = {"screen_id": "main_menu", "step_index": 1, "progress": {}}
    second["after"] = {"screen_id": "phone_menu", "step_index": 2, "progress": {}}
    second["record"]["screen_id"] = "main_menu"
    second["record"]["action"] = "click(100,200)"
    report["history"].append(second)
    report["after"] = second["after"]
    worker.running = False
    worker.done.emit(report)
    _process(app)

    assert page.step_history.rowCount() == 2
    assert page.step_history.item(0, 2).text() == "login#0 -> main_menu#1"
    assert page.step_history.item(1, 2).text() == "main_menu#1 -> phone_menu#2"
    assert page.step_history.item(1, 3).text() == "click(100,200)"
    assert "步数=2/3" in page.step_summary.text()


def test_mock_step_stop_requests_worker_and_preserves_history(task_page) -> None:
    page, _, _, engine, app = task_page
    QTest.mouseClick(page.btn_step, Qt.LeftButton)
    _process(app)
    worker = page.step_worker
    report = _mock_step_report()
    worker.step_done.emit(report["history"][0])
    _process(app)

    QTest.mouseClick(page.btn_stop, Qt.LeftButton)
    _process(app)
    assert worker.stop_requested
    assert "正在停止" in page.status_label.text()
    engine.request_stop.assert_not_called()

    report["stop_reason"] = "user_stopped"
    worker.running = False
    worker.done.emit(report)
    _process(app)
    assert page.status_label.text() == "连续试运行已停止"
    assert page.step_history.rowCount() == 1
    assert page.btn_step.isEnabled()
    assert not page.btn_stop.isEnabled()


def test_mock_step_failure_is_visible_and_retryable(task_page) -> None:
    page, _, _, _, app = task_page
    QTest.mouseClick(page.btn_step, Qt.LeftButton)
    _process(app)
    worker = page.step_worker
    worker.running = False
    worker.failed.emit("RuntimeError: synthetic frame unavailable")
    _process(app)

    assert "synthetic frame unavailable" in page.step_summary.text()
    assert page.btn_step.isEnabled()
    assert page.last_step_report is None
    assert page.recovery_card.isVisible()
    assert page._recovery_kind == "step"
    assert "synthetic frame unavailable" in page.recovery_reason.text()
    assert page.btn_retry.isEnabled()

    QTest.mouseClick(page.btn_retry, Qt.LeftButton)
    _process(app)
    assert page.step_worker is not worker
    assert page.step_worker.isRunning()
    assert not page.recovery_card.isVisible()


def test_save_mock_step_history_is_atomic_and_readable(tmp_path) -> None:
    report = _mock_step_report()
    report["run_id"] = "123456"

    saved = workers_module.save_mock_step_history(report, tmp_path)

    path = Path(saved["path"])
    assert path.name == "mock_step_run_123456.json"
    assert json.loads(path.read_text(encoding="utf-8")) == report
    assert saved["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert not path.with_name(path.name + ".tmp").exists()


def test_save_mock_step_history_reports_write_failure(tmp_path) -> None:
    blocker = tmp_path / "not_a_directory"
    blocker.write_text("blocked", encoding="utf-8")

    with pytest.raises(OSError):
        workers_module.save_mock_step_history(_mock_step_report(), blocker)


def test_load_mock_step_history_validates_and_hashes(tmp_path) -> None:
    report = _mock_step_report()
    report["run_id"] = "123456"
    saved = workers_module.save_mock_step_history(report, tmp_path)

    loaded, digest = workers_module.load_mock_step_history(saved["path"])

    assert loaded == report
    assert digest == saved["sha256"]
    bad = tmp_path / "mock_step_run_bad.json"
    bad.write_text('{"mode":"real","history":[]}', encoding="utf-8")
    with pytest.raises(ValueError, match="不是有效的 mock"):
        workers_module.load_mock_step_history(bad)


def test_history_browser_lists_and_loads_without_execution(task_page, tmp_path) -> None:
    page, _, _, engine, app = task_page
    report = _mock_step_report()
    report["run_id"] = "123456"
    workers_module.save_mock_step_history(report, tmp_path)
    page.mock_step_out_dir = str(tmp_path)

    page._refresh_history_files()
    assert page.history_files_combo.count() == 1
    assert page.btn_load_history.isEnabled()
    QTest.mouseClick(page.btn_load_history, Qt.LeftButton)
    _process(app)

    assert page.last_step_report["run_id"] == "123456"
    assert page.step_history.rowCount() == 1
    assert "记录步骤 1" in page.step_summary.text()
    assert "未执行动作" in page.status_label.text()
    assert page.step_worker is None
    engine.request_stop.assert_not_called()


def test_history_row_selection_updates_step_detail(task_page, tmp_path) -> None:
    page, _, _, engine, app = task_page
    report = _mock_step_report()
    report["run_id"] = "123456"
    second = json.loads(json.dumps(report["history"][0]))
    second["step"] = 2
    second["engine_step"] = 1
    second["before"] = {"screen_id": "main_menu", "step_index": 1, "progress": {}}
    second["after"] = {"screen_id": "phone_menu", "step_index": 2, "progress": {}}
    second["record"]["screen_id"] = "main_menu"
    second["record"]["action"] = "click(100,200)"
    second["evidence"]["frame_seq"] = 8
    second["evidence"]["fusion"]["screen_id"] = "main_menu"
    report["history"].append(second)
    report["steps_executed"] = 2
    workers_module.save_mock_step_history(report, tmp_path)
    page.mock_step_out_dir = str(tmp_path)
    page._refresh_history_files()
    page._load_history_file()
    _process(app)

    page.step_history.setCurrentCell(1, 0)
    _process(app)

    assert "记录步骤 2" in page.step_summary.text()
    assert "main_menu#1 -> phone_menu#2" in page.step_summary.text()
    assert "click(100,200)" in page.step_summary.text()
    assert json.loads(page.step_evidence.toPlainText())["frame_seq"] == 8
    assert page.step_before.pixmap() is not None
    assert page.step_after.pixmap() is not None
    assert "before.png" in page.step_frame_path.text()
    assert page.step_worker is None
    engine.request_stop.assert_not_called()


def test_history_without_step_frames_remains_readable(task_page, tmp_path) -> None:
    page, _, _, _, app = task_page
    report = _mock_step_report()
    report["run_id"] = "123456"
    report["history"][0].pop("frame_path")
    report["history"][0].pop("frame_sha256")
    workers_module.save_mock_step_history(report, tmp_path)
    page.mock_step_out_dir = str(tmp_path)
    page._refresh_history_files()
    page._load_history_file()
    _process(app)

    assert "记录中没有该步画面" in page.step_frame_path.text()
    assert page.step_history.rowCount() == 1
    assert page.step_worker is None


def test_history_browser_reports_corrupt_file(task_page, tmp_path) -> None:
    page, _, _, _, app = task_page
    (tmp_path / "mock_step_run_bad.json").write_text("{broken", encoding="utf-8")
    page.mock_step_out_dir = str(tmp_path)
    page._refresh_history_files()

    QTest.mouseClick(page.btn_load_history, Qt.LeftButton)
    _process(app)

    assert "加载失败" in page.history_browser_status.text()
    assert "JSONDecodeError" in page.history_browser_status.text()


def test_start_without_selected_task_shows_validation(task_page) -> None:
    page, _, _, _, app = task_page
    for editor in page.editors.values():
        editor.check.setChecked(False)

    QTest.mouseClick(page.btn_start, Qt.LeftButton)
    _process(app)

    assert page.status_label.text() == "请先勾选至少一个任务"
    assert page.worker is None
    assert page.btn_start.isEnabled()


def test_start_and_stop_buttons_drive_worker_and_controls(task_page, monkeypatch) -> None:
    page, bus, ctx, engine, app = task_page
    confirm = Mock(side_effect=AssertionError("mock mode must not ask for real-input consent"))
    monkeypatch.setattr(page, "_confirm_real_execution", confirm)
    page.scenario_combo.setCurrentIndex(page.scenario_combo.findData("chest"))
    page.steps_spin.setValue(7)

    QTest.mouseClick(page.btn_start, Qt.LeftButton)
    _process(app)

    worker = page.worker
    assert isinstance(worker, FakeEngineWorker)
    assert (worker.mode, worker.scenario, worker.task_ids, worker.max_steps) == (
        "mock", "chest", ["daily"], 7,
    )
    assert worker.isRunning()
    confirm.assert_not_called()

    bus.publish(Ev.ENGINE, state="running")
    _process(app)
    assert page.status_label.text() == "运行中"
    assert not page.btn_start.isEnabled()
    assert page.btn_pause.isEnabled()
    assert page.btn_stop.isEnabled()
    assert not page.mode_combo.isEnabled()
    assert all(not editor.check.isEnabled() for editor in page.editors.values())

    artifact = os.environ.get("ASTRALPILOT_GUI_ARTIFACT")
    if artifact:
        page.verticalScrollBar().setValue(page.verticalScrollBar().maximum())
        _process(app)
        output = Path(artifact)
        output.parent.mkdir(parents=True, exist_ok=True)
        assert page.grab().save(str(output))

    QTest.mouseClick(page.btn_stop, Qt.LeftButton)
    _process(app)
    assert worker.aborted
    engine.request_stop.assert_called_once_with()
    assert page.status_label.text() == "停止请求已发出…"

    bus.publish(Ev.ENGINE, state="idle")
    worker.finish()
    _process(app)
    assert page.status_label.text() == "空闲"
    assert page.btn_start.isEnabled()
    assert not page.btn_pause.isEnabled()
    assert not page.btn_stop.isEnabled()
    assert page.mode_combo.isEnabled()
    assert all(editor.check.isEnabled() for editor in page.editors.values())


def test_real_mode_requires_preflight_before_confirmation(task_page, monkeypatch) -> None:
    page, _, _, _, app = task_page
    confirm = Mock(return_value=True)
    monkeypatch.setattr(page, "_confirm_real_execution", confirm)
    page.mode_combo.setCurrentIndex(1)

    QTest.mouseClick(page.btn_start, Qt.LeftButton)
    _process(app)

    confirm.assert_not_called()
    assert page.worker is None
    assert page.status_label.text() == "请先完成运行前检查"


def test_task_preflight_uses_wait_retry_config(task_page) -> None:
    page, _, _, _, app = task_page
    page.ctx.cfg.set("game.preflight_wait_seconds", 1.5)
    page.ctx.cfg.set("game.preflight_interval_seconds", 0.2)
    page.ctx.cfg.set("game.preflight_capture_attempts", 3)
    page.mode_combo.setCurrentIndex(1)

    QTest.mouseClick(page.btn_preflight, Qt.LeftButton)
    _process(app)
    worker = page.preflight_worker

    assert worker.wait_seconds == 1.5
    assert worker.interval_seconds == 0.2
    assert worker.capture_attempt_limit == 3
    worker.done.emit(_preflight_report())
    _process(app)
    assert page._preflight_ok is True


def test_preflight_success_enables_confirmation(task_page) -> None:
    page, _, _, _, app = task_page
    assert not page.btn_preflight.isEnabled()

    worker = _complete_preflight(page, app)

    assert page._preflight_ok is True
    assert page.btn_preflight.isEnabled()
    assert page.btn_send_diagnostic.isEnabled()
    assert not page.btn_enqueue_rejection.isEnabled()
    assert page.preflight_preview.pixmap() is not None
    assert not page.preflight_preview.pixmap().isNull()
    assert "1920x1080" in page.preflight_label.text()
    assert "12.34ms" in page.preflight_label.text()
    assert "未发送输入" in page.preflight_label.text()
    assert page.status_label.text() == "运行前检查通过，请识别这张画面"
    assert worker.running is False


def test_preflight_frame_can_be_sent_to_diagnostic(task_page, monkeypatch) -> None:
    page, _, _, _, app = task_page
    _complete_preflight(page, app)
    diagnostic = SimpleNamespace(analyze_image=Mock(return_value=True))
    window = SimpleNamespace(diagnostic=diagnostic, switchTo=Mock())
    monkeypatch.setattr(tasks_module.TasksPage, "window", lambda self: window)

    QTest.mouseClick(page.btn_send_diagnostic, Qt.LeftButton)
    _process(app)

    window.switchTo.assert_called_once_with(diagnostic)
    diagnostic.analyze_image.assert_called_once_with(
        _preflight_report()["path"], "daily", notify_preflight=True,
    )
    assert page.worker is None


def test_preflight_failure_is_visible_and_blocks_start(task_page, monkeypatch) -> None:
    page, _, _, _, app = task_page
    confirm = Mock(return_value=True)
    monkeypatch.setattr(page, "_confirm_real_execution", confirm)
    _complete_preflight(page, app)
    assert not page.preflight_preview.pixmap().isNull()
    QTest.mouseClick(page.btn_preflight, Qt.LeftButton)
    worker = page.preflight_worker
    worker.running = False
    worker.failed.emit("GameWindowNotFoundError: 未找到游戏窗口")
    _process(app)

    assert page._preflight_ok is False
    assert page.btn_preflight.isEnabled()
    assert not page.btn_send_diagnostic.isEnabled()
    assert page.preflight_preview.pixmap().isNull()
    assert page.preflight_preview.text() == "检查通过后显示画面"
    assert "GameWindowNotFoundError" in page.preflight_label.text()
    QTest.mouseClick(page.btn_start, Qt.LeftButton)
    _process(app)
    confirm.assert_not_called()
    assert page.worker is None


def test_preflight_unreadable_preview_blocks_start(task_page) -> None:
    page, _, _, _, app = task_page
    page.mode_combo.setCurrentIndex(1)
    QTest.mouseClick(page.btn_preflight, Qt.LeftButton)
    worker = page.preflight_worker
    worker.running = False
    report = _preflight_report()
    report["path"] = "D:/xiix/missing_preflight.png"
    worker.done.emit(report)
    _process(app)

    assert page._preflight_ok is False
    assert page.preflight_report is None
    assert page.preflight_preview.pixmap().isNull()
    assert "检查画面无法读取" in page.preflight_label.text()


def test_real_start_requires_diagnostic_gate(task_page, monkeypatch) -> None:
    page, _, _, _, app = task_page
    confirm = Mock(return_value=True)
    monkeypatch.setattr(page, "_confirm_real_execution", confirm)
    _complete_preflight(page, app)

    QTest.mouseClick(page.btn_start, Qt.LeftButton)
    _process(app)

    confirm.assert_not_called()
    assert page.worker is None
    assert page.status_label.text() == "请先通过识别检查（识别这张画面）"


def test_diagnostic_gate_rejects_unknown_and_low_confidence(task_page) -> None:
    page, _, _, _, app = task_page
    _complete_preflight(page, app)
    path = page.preflight_report["path"]

    page._diagnostic_pending = True
    page._on_preflight_diagnostic_done({
        "image_path": path, "primary": "unknown", "confidence": 0.99, "known": False,
    })
    assert page._diagnostic_gate_ok is False
    assert "可信=False" in page.diagnostic_gate_label.text()
    assert page.nn_evidence_label.text() == "识别参考：无 AI 判断信息"

    page._diagnostic_pending = True
    page._on_preflight_diagnostic_done({
        "image_path": path, "primary": "battle", "confidence": 0.44, "known": True,
    })
    assert page._diagnostic_gate_ok is False
    assert "可信度=0.440" in page.diagnostic_gate_label.text()


def test_diagnostic_gate_rejects_nn_unknown_despite_fusion_known(task_page) -> None:
    page, _, _, _, app = task_page
    _complete_preflight(page, app)
    page._diagnostic_pending = True
    page._on_preflight_diagnostic_done({
        "image_path": page.preflight_report["path"],
        "primary": "battle",
        "confidence": 1.0,
        "known": True,
        "nn": {
            "labels": {"unknown": 0.68, "phone_menu": 0.62},
            "known": False,
            "ood_score": 0.4862,
            "model_version": "onnx:uinet",
        },
    })

    assert page._diagnostic_gate_ok is False
    assert "AI熟悉=False" in page.diagnostic_gate_label.text()
    assert "熟悉=False" in page.nn_evidence_label.text()
    assert "陌生度=0.4862" in page.nn_evidence_label.text()


def test_diagnostic_failure_blocks_gate(task_page) -> None:
    page, _, _, _, app = task_page
    _complete_preflight(page, app)
    page._diagnostic_pending = True
    page._on_preflight_diagnostic_failed("RuntimeError: simulated diagnostic failure")

    assert page._diagnostic_gate_ok is False
    assert page._diagnostic_pending is False
    assert "RuntimeError" in page.diagnostic_gate_label.text()


def test_diagnostic_gate_accepts_known_and_rejects_stale_path(task_page) -> None:
    page, _, _, _, app = task_page
    _complete_preflight(page, app)
    _pass_diagnostic_gate(page)
    assert page._diagnostic_gate_ok is True
    assert not page.btn_enqueue_rejection.isEnabled()
    assert "识别检查通过" in page.diagnostic_gate_label.text()
    evidence = page.nn_evidence_label.text()
    assert "模型=test-nn" in evidence
    assert "熟悉=True" in evidence
    assert "陌生度=0.12" in evidence
    assert "battle=0.990" in evidence

    page._diagnostic_pending = True
    page._on_preflight_diagnostic_done({
        "image_path": "D:/xiix/stale.png", "primary": "battle", "confidence": 1.0,
        "known": True,
    })
    assert page._diagnostic_gate_ok is False
    assert "不匹配" in page.diagnostic_gate_label.text()


def test_rejected_frame_is_copied_and_recorded_for_labeling(task_page, monkeypatch, tmp_path) -> None:
    page, _, ctx, _, app = task_page
    _complete_preflight(page, app)
    _reject_diagnostic_gate(page)
    queue = tmp_path / "unknown"
    store = Mock()
    store.add_label.return_value = 77
    ctx.store = store
    ctx.unknown_frames_dir = lambda: queue
    labeling = SimpleNamespace(refresh=Mock())
    window = SimpleNamespace(labeling=labeling, switchTo=Mock())
    monkeypatch.setattr(tasks_module.TasksPage, "window", lambda self: window)

    QTest.mouseClick(page.btn_enqueue_rejection, Qt.LeftButton)
    _process(app)

    assert page._rejection_queued is True
    assert not page.btn_enqueue_rejection.isEnabled()
    assert page.status_label.text() == "画面已加入待标注：label_id=77"
    images = list(queue.glob("reject_*.png"))
    assert len(images) == 1
    sidecar = json.loads(images[0].with_suffix(".json").read_text(encoding="utf-8"))
    assert sidecar["primary"] == "battle"
    assert sidecar["candidate_labels"] == ["unknown", "phone_menu", "battle"]
    assert sidecar["nn"]["ood_score"] == 0.4862
    record = store.add_label.call_args.args[0]
    assert record.frame_path == str(images[0])
    assert record.screen_id == "battle"
    assert record.kind == "rejected"
    assert record.labels == "unknown;phone_menu;battle"
    assert record.meta["source_sha256"] == sidecar["source_sha256"]
    window.switchTo.assert_called_once_with(labeling)
    labeling.refresh.assert_called_once_with()

    page._enqueue_rejected_frame()
    assert store.add_label.call_count == 1


def test_rejected_frame_enqueue_failure_is_visible(task_page, monkeypatch, tmp_path) -> None:
    page, _, ctx, _, app = task_page
    _complete_preflight(page, app)
    _reject_diagnostic_gate(page)
    ctx.store = Mock()
    ctx.store.add_label.side_effect = RuntimeError("database unavailable")
    ctx.unknown_frames_dir = lambda: tmp_path / "unknown"
    window = SimpleNamespace(labeling=SimpleNamespace(refresh=Mock()), switchTo=Mock())
    monkeypatch.setattr(tasks_module.TasksPage, "window", lambda self: window)

    QTest.mouseClick(page.btn_enqueue_rejection, Qt.LeftButton)
    _process(app)

    assert page._rejection_queued is False
    assert page.btn_enqueue_rejection.isEnabled()
    assert "database unavailable" in page.status_label.text()
    window.switchTo.assert_not_called()


def test_real_mode_cancel_does_not_create_worker(task_page, monkeypatch) -> None:
    page, _, ctx, _, app = task_page
    confirm = Mock(return_value=False)
    monkeypatch.setattr(page, "_confirm_real_execution", confirm)
    _complete_preflight(page, app)
    _pass_diagnostic_gate(page)

    assert page.banner.isVisible()
    assert not page.scenario_combo.isEnabled()
    assert ctx.mode == "real"

    QTest.mouseClick(page.btn_start, Qt.LeftButton)
    _process(app)

    confirm.assert_called_once_with()
    assert page.worker is None
    assert page.status_label.text() == "已取消真实模式执行；未创建引擎或输入控制器"
    assert page.btn_start.isEnabled()


def test_real_mode_confirmation_allows_fake_worker(task_page, monkeypatch) -> None:
    page, _, _, _, app = task_page
    confirm = Mock(return_value=True)
    monkeypatch.setattr(page, "_confirm_real_execution", confirm)
    _complete_preflight(page, app)
    _pass_diagnostic_gate(page)

    QTest.mouseClick(page.btn_start, Qt.LeftButton)
    _process(app)

    confirm.assert_called_once_with()
    assert isinstance(page.worker, FakeEngineWorker)
    assert page.worker.mode == "real"
    assert page.worker.isRunning()


def test_real_confirmation_dialog_defaults_to_cancel(task_page, monkeypatch) -> None:
    page, _, _, _, _ = task_page
    captured = {}

    class FakeButton:
        def __init__(self, name):
            self.name = name
            self.text = ""
            self.default = False
            self.focused = False

        def setText(self, text):
            self.text = text

        def setDefault(self, value):
            self.default = value

        def setFocus(self):
            self.focused = True

    class FakeDialog:
        def __init__(self, title, content, parent):
            captured.update(title=title, content=content, parent=parent)
            self.yesButton = FakeButton("yes")
            self.cancelButton = FakeButton("cancel")
            captured["dialog"] = self

        def exec(self):
            return QDialog.Rejected

    monkeypatch.setattr(tasks_module, "MessageBox", FakeDialog)

    assert page._confirm_real_execution() is False
    assert captured["title"] == "真实游戏输入风险确认"
    assert "不可逆封号" in captured["content"]
    assert "不读取游戏内存" in captured["content"]
    assert captured["parent"] is page.window()
    dialog = captured["dialog"]
    assert dialog.yesButton.text == "我已知晓风险，允许发送输入"
    assert dialog.cancelButton.text == "取消，不发送输入"
    assert dialog.cancelButton.default is True
    assert dialog.yesButton.default is False
    assert dialog.cancelButton.focused is True


def test_worker_failure_is_visible_and_controls_recover(task_page) -> None:
    page, bus, _, _, app = task_page
    QTest.mouseClick(page.btn_start, Qt.LeftButton)
    _process(app)
    worker = page.worker
    assert worker is not None

    bus.publish(Ev.ENGINE, state="running")
    _process(app)
    worker.failed.emit("ValueError: simulated worker failure")
    bus.publish(Ev.ENGINE, state="idle")
    worker.finish()
    _process(app)

    assert page.status_label.text() == "失败：ValueError: simulated worker failure"
    assert page.btn_start.isEnabled()
    assert not page.btn_stop.isEnabled()
    assert page.mode_combo.isEnabled()
    assert page.recovery_card.isVisible()
    assert page.recovery_reason.text() == "ValueError: simulated worker failure"
    assert page.btn_retry.isEnabled()
    assert page.recovery_preview.text() == "没有可用画面"

    QTest.mouseClick(page.btn_retry, Qt.LeftButton)
    _process(app)
    retry_worker = page.worker
    assert retry_worker is not worker
    assert retry_worker.isRunning()
    assert retry_worker.mode == "mock"
    assert not page.recovery_card.isVisible()


def test_task_failure_keeps_recovery_card_after_engine_idle(task_page) -> None:
    page, bus, _, _, app = task_page
    QTest.mouseClick(page.btn_start, Qt.LeftButton)
    _process(app)
    worker = page.worker

    bus.publish(Ev.TASK, task_id="daily", status="failed", percent=20.0,
                message="子目标未达成：每日签到", metrics={"steps": 1})
    bus.publish(Ev.ENGINE, state="idle")
    worker.finish()
    _process(app)

    assert page.recovery_card.isVisible()
    assert page.recovery_reason.text() == "子目标未达成：每日签到"
    assert page.status_label.text() == "失败：子目标未达成：每日签到"
    assert page.btn_retry.isEnabled()


def test_recovery_preview_renders_and_dismisses(task_page) -> None:
    page, _, ctx, _, app = task_page
    ctx.preview_frame = lambda: np.zeros((90, 160, 3), dtype=np.uint8)
    page._show_recovery("运行失败", "RuntimeError: preview test")
    _process(app)

    assert page.recovery_card.isVisible()
    assert page.recovery_preview.pixmap() is not None
    assert not page.recovery_preview.pixmap().isNull()

    QTest.mouseClick(page.btn_dismiss_recovery, Qt.LeftButton)
    _process(app)
    assert not page.recovery_card.isVisible()
    assert not page._recovery_active
    assert not page.btn_retry.isEnabled()


def test_real_mode_recovery_disables_retry_and_takeover_stops(task_page) -> None:
    page, _, _, engine, app = task_page
    page.mode_combo.setCurrentIndex(1)
    page._show_recovery("运行失败", "GameWindowNotFoundError: 未找到游戏窗口")
    _process(app)

    assert page.recovery_card.isVisible()
    assert not page.btn_retry.isEnabled()
    assert "重新运行“运行前检查”" in page.recovery_advice.text()

    QTest.mouseClick(page.btn_takeover, Qt.LeftButton)
    _process(app)
    engine.request_stop.assert_called_once_with()
    assert page.status_label.text() == "已请求停止自动操作，请人工处理"
    assert not page.btn_takeover.isEnabled()
    assert page.worker is None


def test_model_iteration_click_disables_button_and_failure_recovers(model_page) -> None:
    page, ctx, app = model_page

    QTest.mouseClick(page.btn_iterate, Qt.LeftButton)
    _process(app)

    worker = page.iter_worker
    assert isinstance(worker, FakeIterationWorker)
    assert worker.isRunning()
    assert not page.btn_iterate.isEnabled()
    assert page.iter_status.text().startswith("进行中")

    QTest.mouseClick(page.btn_iterate, Qt.LeftButton)
    _process(app)
    assert page.iter_worker is worker

    worker.running = False
    worker.failed.emit("RuntimeError: simulated iteration failure")
    _process(app)

    assert page.btn_iterate.isEnabled()
    assert page.iter_status.text() == "模型更新失败"
    assert page.iter_reason.text() == "RuntimeError: simulated iteration failure"
    ctx.improver.run_iteration.assert_not_called()

    artifact = os.environ.get("ASTRALPILOT_MODEL_GUI_ARTIFACT")
    if artifact:
        output = Path(artifact)
        output.parent.mkdir(parents=True, exist_ok=True)
        assert page.grab().save(str(output))


def test_model_iteration_success_renders_report_and_recovers(model_page) -> None:
    page, ctx, app = model_page
    report = {
        "accepted": True,
        "rolled_back": False,
        "trained": True,
        "new_labels": 3,
        "dataset_total": 100,
        "seconds": 1.25,
        "reason": "all regression gates passed",
        "previous": {
            "val": {"acc": 0.91, "f1_macro_top1": 0.88},
            "open_set": {"auroc": 0.95, "fpr95": 0.06},
        },
        "current": {
            "val": {"acc": 0.93, "f1_macro_top1": 0.90},
            "open_set": {"auroc": 0.97, "fpr95": 0.04},
        },
    }

    QTest.mouseClick(page.btn_iterate, Qt.LeftButton)
    _process(app)
    worker = page.iter_worker
    assert isinstance(worker, FakeIterationWorker)
    assert not page.btn_iterate.isEnabled()

    page.info_worker.running = False
    worker.running = False
    worker.done.emit(report)
    _process(app)

    assert page.btn_iterate.isEnabled()
    assert page.iter_status.text() == "已采用｜完成训练=是｜新增标注=3｜训练数据=100｜耗时=1.25s"
    assert page.iter_reason.text() == "all regression gates passed"
    assert page.compare.rowCount() == 4
    expected = (
        ("0.9100", "0.9300"),
        ("0.8800", "0.9000"),
        ("0.9500", "0.9700"),
        ("0.0600", "0.0400"),
    )
    for row, (previous, current) in enumerate(expected):
        assert page.compare.item(row, 0).text() == model_module.METRIC_LABELS[
            model_module.METRIC_ROWS[row][0]
        ]
        assert page.compare.item(row, 1).text() == previous
        assert page.compare.item(row, 2).text() == current
    assert isinstance(page.info_worker, FakeModelInfoWorker)
    assert page.info_worker.isRunning()
    ctx.improver.run_iteration.assert_not_called()

    artifact = os.environ.get("ASTRALPILOT_MODEL_SUCCESS_ARTIFACT")
    if artifact:
        output = Path(artifact)
        output.parent.mkdir(parents=True, exist_ok=True)
        assert page.grab().save(str(output))


def test_model_page_uses_plain_chinese_labels(model_page) -> None:
    page, _, _ = model_page

    assert page.btn_iterate.text() == "更新一次模型"
    assert page.compare.horizontalHeaderItem(0).text() == "检查项目"
    assert page.compare.horizontalHeaderItem(1).text() == "更新前"
    assert page.compare.horizontalHeaderItem(2).text() == "更新后"
    assert page.versions.horizontalHeaderItem(3).text() == "准确率"
    assert "训练数据共" in page.ds_label.text()
    assert "待处理标注" in page.ds_label.text()


def test_model_info_uses_plain_chinese_explanations(model_page) -> None:
    page, _, _ = model_page
    page._on_model_info({
        "ready": True,
        "backend": "onnx",
        "device": "cuda",
        "input": "448x256",
        "num_labels": 21,
        "ood": True,
        "ood_threshold": 0.2739,
        "ood_bank": 1960,
        "avg_ms": 9.55,
        "stats": {"calls": 12},
    })

    text = page.model_label.text()
    assert "运行方式=onnx" in text
    assert "陌生画面检测=开启" in text
    assert "平均识别=9.55ms" in text
    assert "已调用=12" in text


def test_preflight_worker_reports_read_only_success(monkeypatch, tmp_path) -> None:
    from scripts import verify_real_preflight

    made = []

    class FakeCapture:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.hwnd = 4321
            self.window = SimpleNamespace(title="崩坏：星穹铁道", class_name="UnityWndClass")
            self.backend = "printwindow"
            self.closed = False
            made.append(self)

        def open(self):
            return None

        def grab(self):
            return np.zeros((1080, 1920, 3), dtype=np.uint8)

        def close(self):
            self.closed = True

    window = SimpleNamespace(
        hwnd=4321, title="崩坏：星穹铁道", class_name="UnityWndClass",
        client_size=(1920, 1080), dpi_scale=1.0,
    )
    monkeypatch.setattr(verify_real_preflight, "find_game_window", Mock(return_value=window))
    monkeypatch.setattr(verify_real_preflight, "WindowCapture", FakeCapture)
    monkeypatch.setattr(verify_real_preflight, "is_foreground", Mock(return_value=True))
    monkeypatch.setattr(verify_real_preflight, "is_iconic", Mock(return_value=False))
    monkeypatch.setattr(verify_real_preflight, "is_occluded", Mock(return_value=False))
    results = []
    errors = []
    worker = RealModePreflightWorker(Config(), out_dir=tmp_path)
    worker.done.connect(results.append)
    worker.failed.connect(errors.append)
    worker.run()

    assert errors == []
    assert len(results) == 1
    report = results[0]
    assert report["hwnd"] == 4321
    assert Path(report["path"]).is_file()
    assert Path(report["path"]).stat().st_size > 0
    assert report["title"] == "崩坏：星穹铁道"
    assert (report["width"], report["height"]) == (1920, 1080)
    assert report["background"] is True
    assert report["input_controller_created"] is False
    assert report["keyboard_mouse_input_sent"] is False
    assert made[0].kwargs["background"] is True
    assert made[0].kwargs["backend"] == "printwindow"
    assert made[0].closed is True


def test_preflight_worker_rejects_non_16_9(monkeypatch, tmp_path) -> None:
    from scripts import verify_real_preflight

    class FakeCapture:
        hwnd = 4321
        window = SimpleNamespace(title="崩坏：星穹铁道", class_name="UnityWndClass")
        backend = "printwindow"

        def __init__(self, **kwargs):
            self.closed = False

        def open(self):
            return None

        def grab(self):
            return np.zeros((1000, 1600, 3), dtype=np.uint8)

        def close(self):
            self.closed = True

    window = SimpleNamespace(
        hwnd=4321, title="崩坏：星穹铁道", class_name="UnityWndClass",
        client_size=(1600, 1000), dpi_scale=1.0,
    )
    monkeypatch.setattr(verify_real_preflight, "find_game_window", Mock(return_value=window))
    monkeypatch.setattr(verify_real_preflight, "WindowCapture", FakeCapture)
    monkeypatch.setattr(verify_real_preflight, "is_foreground", Mock(return_value=True))
    monkeypatch.setattr(verify_real_preflight, "is_iconic", Mock(return_value=False))
    monkeypatch.setattr(verify_real_preflight, "is_occluded", Mock(return_value=False))
    results = []
    errors = []
    worker = RealModePreflightWorker(Config(), out_dir=tmp_path)
    worker.done.connect(results.append)
    worker.failed.connect(errors.append)
    worker.run()

    assert results == []
    assert errors == ["ValueError: 截图必须为 16:9，实际为 1600x1000"]


def test_preflight_worker_passes_wait_retry_contract(monkeypatch, tmp_path) -> None:
    from scripts import verify_real_preflight

    runner = Mock(return_value=({"capture_succeeded": True}, 0))
    monkeypatch.setattr(verify_real_preflight, "run_preflight", runner)
    results = []
    worker = RealModePreflightWorker(
        Config(), out_dir=tmp_path, wait_seconds=1.5,
        interval_seconds=0.2, capture_attempt_limit=3,
    )
    worker.done.connect(results.append)

    worker.run()

    assert results == [{"capture_succeeded": True}]
    runner.assert_called_once_with(
        str(tmp_path), worker.cfg, wait_seconds=1.5,
        interval_seconds=0.2, capture_attempt_limit=3,
    )


def test_engine_worker_passes_asset_store_to_task(monkeypatch) -> None:
    asset_store = object()
    navigator = object()
    experience_store = object()
    env = Mock()
    env.scenario = "daily"
    engine = Mock()
    engine.state.stop_requested = False
    engine.run_task.return_value = SimpleNamespace(
        status=SimpleNamespace(value="success"), message="ok",
    )
    stack = {
        "engine": engine,
        "store": asset_store,
        "navigator": navigator,
        "capture": SimpleNamespace(env=env),
    }
    ctx = SimpleNamespace(
        cfg=object(), store=experience_store, env=env, stack=stack, scenario="daily",
        ensure_stack=Mock(return_value=stack), ensure_mock_env=Mock(return_value=env),
    )
    worker = EngineWorker(ctx, "mock", "daily", ["daily"], 10)
    task = object()
    captured = {}

    def fake_build_task(task_id, cfg, store, nav):
        captured.update(task_id=task_id, cfg=cfg, store=store, navigator=nav)
        return task

    monkeypatch.setattr("astralpilot.tasks.build_task", fake_build_task)
    worker.run()

    assert captured == {
        "task_id": "daily", "cfg": ctx.cfg, "store": asset_store, "navigator": navigator,
    }
    engine.run_task.assert_called_once_with(task, max_steps=10)
    assert worker.progress is engine.run_task.return_value


def test_engine_worker_resets_mock_environment_for_each_task(monkeypatch) -> None:
    env = Mock()
    env.scenario = "daily"
    engine = Mock()
    engine.state.stop_requested = False
    engine.run_task.return_value = SimpleNamespace(
        status=SimpleNamespace(value="success"), message="ok",
    )
    stack = {
        "engine": engine,
        "store": object(),
        "navigator": object(),
        "capture": SimpleNamespace(env=env, close=Mock()),
        "controller": SimpleNamespace(close=Mock()),
        "experience": SimpleNamespace(close=Mock()),
    }
    ctx = SimpleNamespace(
        cfg=object(), env=env, stack=stack, scenario="daily",
        ensure_mock_env=Mock(return_value=env), ensure_stack=Mock(return_value=stack),
    )
    worker = EngineWorker(
        ctx, "mock", "daily", ["daily", "main_story", "chest", "farming"], 10,
    )
    monkeypatch.setattr("astralpilot.tasks.build_task", lambda *_args: object())

    worker.run()

    assert [call.args[0] for call in env.reset.call_args_list] == [
        "daily", "main_story", "chest", "farming",
    ]
    assert engine.run_task.call_count == 4


def test_engine_worker_rebuilds_mock_stack_when_scenario_changes(monkeypatch) -> None:
    old_env = Mock()
    old_env.scenario = "daily"
    new_env = Mock()
    new_env.scenario = "main_story"
    old_engine = Mock()
    old_engine.state.stop_requested = False
    old_engine.run_task.return_value = SimpleNamespace(
        status=SimpleNamespace(value="success"), message="ok",
    )
    new_engine = Mock()
    new_engine.state.stop_requested = False
    new_engine.run_task.return_value = SimpleNamespace(
        status=SimpleNamespace(value="success"), message="ok",
    )
    old_experience = SimpleNamespace(close=Mock())
    old_stack = {
        "engine": old_engine,
        "store": object(),
        "navigator": object(),
        "capture": SimpleNamespace(env=old_env),
        "experience": old_experience,
    }
    new_stack = {
        "engine": new_engine,
        "store": object(),
        "navigator": object(),
        "capture": SimpleNamespace(env=new_env),
        "experience": SimpleNamespace(close=Mock()),
    }
    ctx = SimpleNamespace(
        cfg=object(), env=old_env, stack=old_stack, scenario="daily",
        ensure_stack=Mock(side_effect=[old_stack, new_stack]),
    )

    def ensure_env(scenario):
        if scenario == "main_story":
            ctx.stack = None
            return new_env
        return old_env

    ctx.ensure_mock_env = Mock(side_effect=ensure_env)
    worker = EngineWorker(ctx, "mock", "daily", ["daily", "main_story"], 10)
    monkeypatch.setattr("astralpilot.tasks.build_task", lambda *_args: object())

    worker.run()

    old_experience.close.assert_called_once_with()
    assert ctx.ensure_stack.call_args_list[-1].args == ("mock", "main_story")
    old_engine.run_task.assert_called_once()
    new_engine.run_task.assert_called_once()


def test_engine_worker_single_mock_task_honors_selected_scenario(monkeypatch) -> None:
    env = Mock()
    env.scenario = "daily"
    engine = Mock()
    engine.state.stop_requested = False
    engine.run_task.return_value = SimpleNamespace(
        status=SimpleNamespace(value="success"), message="ok",
    )
    stack = {
        "engine": engine,
        "store": object(),
        "navigator": object(),
        "capture": SimpleNamespace(env=env, close=Mock()),
    }
    ctx = SimpleNamespace(
        cfg=object(), env=env, stack=stack, scenario="daily",
        ensure_mock_env=Mock(return_value=env), ensure_stack=Mock(return_value=stack),
    )
    worker = EngineWorker(ctx, "mock", "stress", ["daily"], 10)
    monkeypatch.setattr("astralpilot.tasks.build_task", lambda *_args: object())

    worker.run()

    env.reset.assert_called_once_with("stress")


def test_engine_worker_real_mode_does_not_reset_mock_environment(monkeypatch) -> None:
    env = Mock()
    engine = Mock()
    engine.state.stop_requested = False
    engine.run_task.return_value = SimpleNamespace(
        status=SimpleNamespace(value="success"), message="ok",
    )
    stack = {"engine": engine, "store": object(), "navigator": object()}
    ctx = SimpleNamespace(
        cfg=object(), env=env, stack=stack,
        ensure_mock_env=Mock(), ensure_stack=Mock(return_value=stack),
    )
    worker = EngineWorker(ctx, "real", "daily", ["daily"], 10)
    monkeypatch.setattr("astralpilot.tasks.build_task", lambda *_args: object())

    worker.run()

    env.reset.assert_not_called()
    ctx.ensure_mock_env.assert_not_called()


def test_tasks_page_uses_context_scenario(qapp, monkeypatch) -> None:
    monkeypatch.setattr(tasks_module, "EngineWorker", FakeEngineWorker)
    ctx = SimpleNamespace(cfg=Config(), mode="mock", engine=Mock(), scenario="main_story")
    page = tasks_module.TasksPage(ctx, BusBridge())

    assert page.scenario_combo.currentText() == "主线推进"
    assert page.scenario_combo.currentData() == "main_story"
    page.close()
