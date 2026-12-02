"""目标采集 GUI 页面测试。"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import numpy as np
import pytest

pytest.importorskip("PySide6", reason="GUI extra is not installed")
pytest.importorskip("qfluentwidgets", reason="GUI extra is not installed")

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from astralpilot.core.config import Config
from astralpilot.gui.app import _register_cjk_fonts
from astralpilot.gui.pages import target_capture as target_module


class FakeCaptureWorker(QObject):
    done = Signal(dict)
    progress = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        cfg,
        out_dir,
        label,
        max_attempts=6,
        interval_seconds=2.0,
        static_frame_limit=3,
        background=True,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.out_dir = str(out_dir)
        self.label = label
        self.max_attempts = int(max_attempts)
        self.interval_seconds = float(interval_seconds)
        self.static_frame_limit = int(static_frame_limit)
        self.background = bool(background)
        self.running = False
        self.stopped = False

    def request_stop(self) -> None:
        self.stopped = True

    def start(self) -> None:
        self.running = True

    def isRunning(self) -> bool:
        return self.running

    def finish(self, payload: dict) -> None:
        self.running = False
        self.done.emit(payload)

    def fail(self, message: str) -> None:
        self.running = False
        self.failed.emit(message)


class FakePreflightWorker(QObject):
    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        source_report_path,
        *,
        label,
        corpus_dir,
        jsonl_path,
        dataset_dir,
        out_report_path,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.source_report_path = str(source_report_path)
        self.label = label
        self.corpus_dir = str(corpus_dir)
        self.jsonl_path = str(jsonl_path)
        self.dataset_dir = str(dataset_dir)
        self.out_report_path = str(out_report_path)
        self.running = False

    def start(self) -> None:
        self.running = True

    def isRunning(self) -> bool:
        return self.running

    def finish(self, result: dict) -> None:
        self.running = False
        self.done.emit(result)

    def fail(self, message: str) -> None:
        self.running = False
        self.failed.emit(message)


class FakeCandidateQueueWorker(QObject):
    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        cfg,
        capture_report_path,
        *,
        label,
        audit_report_path,
        queue_dir,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.capture_report_path = str(capture_report_path)
        self.label = label
        self.audit_report_path = str(audit_report_path)
        self.queue_dir = str(queue_dir)
        self.running = False

    def start(self) -> None:
        self.running = True

    def isRunning(self) -> bool:
        return self.running

    def finish(self, result: dict) -> None:
        self.running = False
        self.done.emit(result)

    def fail(self, message: str) -> None:
        self.running = False
        self.failed.emit(message)


class FakeObserverWorker(QObject):
    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        cfg,
        out_dir,
        task_id="daily",
        max_attempts=20,
        interval_seconds=1.0,
        background=True,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.out_dir = str(out_dir)
        self.task_id = task_id
        self.max_attempts = int(max_attempts)
        self.interval_seconds = float(interval_seconds)
        self.background = bool(background)
        self.running = False
        self.stopped = False

    def request_stop(self) -> None:
        self.stopped = True

    def start(self) -> None:
        self.running = True

    def isRunning(self) -> bool:
        return self.running

    def finish(self, report: dict) -> None:
        self.running = False
        self.done.emit(report)

    def fail(self, message: str) -> None:
        self.running = False
        self.failed.emit(message)


class FakeImportWorker(QObject):
    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        source_report_path,
        *,
        label,
        corpus_dir,
        jsonl_path,
        dataset_dir,
        out_report_path,
        note="",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.source_report_path = str(source_report_path)
        self.label = label
        self.corpus_dir = str(corpus_dir)
        self.jsonl_path = str(jsonl_path)
        self.dataset_dir = str(dataset_dir)
        self.out_report_path = str(out_report_path)
        self.note = note
        self.running = False

    def start(self) -> None:
        self.running = True

    def isRunning(self) -> bool:
        return self.running

    def finish(self, result: dict) -> None:
        self.running = False
        self.done.emit(result)

    def fail(self, message: str) -> None:
        self.running = False
        self.failed.emit(message)


class FakeUserScreenshotImportWorker(QObject):
    done = Signal(dict)
    failed = Signal(str)
    finished = Signal()

    def __init__(
        self,
        image_paths,
        *,
        label,
        provenance,
        corpus_dir,
        jsonl_path,
        dataset_dir,
        out_report_path,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.image_paths = [str(path) for path in image_paths]
        self.label = label
        self.provenance = provenance
        self.corpus_dir = str(corpus_dir)
        self.jsonl_path = str(jsonl_path)
        self.dataset_dir = str(dataset_dir)
        self.out_report_path = str(out_report_path)
        self.running = False

    def start(self) -> None:
        self.running = True

    def isRunning(self) -> bool:
        return self.running

    def finish(self, result: dict) -> None:
        self.running = False
        self.done.emit(result)
        self.finished.emit()

    def fail(self, message: str) -> None:
        self.running = False
        self.failed.emit(message)
        self.finished.emit()


class FakeUserScreenshotEvaluationWorker(QObject):
    done = Signal(dict)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, import_root, *, out_path, min_known_rate=0.95, parent=None) -> None:
        super().__init__(parent)
        self.import_root = str(import_root)
        self.out_path = str(out_path)
        self.min_known_rate = min_known_rate
        self.running = False

    def start(self) -> None:
        self.running = True

    def isRunning(self) -> bool:
        return self.running

    def finish(self, result: dict) -> None:
        self.running = False
        self.done.emit(result)
        self.finished.emit()

    def fail(self, message: str) -> None:
        self.running = False
        self.failed.emit(message)
        self.finished.emit()


class FakeUserScreenshotTrainingWorker(QObject):
    done = Signal(dict)
    failed = Signal(str)
    finished = Signal()

    def __init__(
        self,
        root,
        *,
        dataset_build_report,
        evaluation_report,
        model_dir,
        out_report,
        epochs=5,
        device="auto",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.root = str(root)
        self.dataset_build_report = str(dataset_build_report)
        self.evaluation_report = str(evaluation_report)
        self.model_dir = str(model_dir)
        self.out_report = str(out_report)
        self.epochs = epochs
        self.device = device
        self.running = False

    def start(self) -> None:
        self.running = True

    def isRunning(self) -> bool:
        return self.running

    def finish(self, result: dict) -> None:
        self.running = False
        self.done.emit(result)
        self.finished.emit()

    def fail(self, message: str) -> None:
        self.running = False
        self.failed.emit(message)
        self.finished.emit()


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _register_cjk_fonts()
    app.setFont(QFont("Microsoft YaHei", 10))
    yield app
    app.quit()
    app.processEvents()


@pytest.fixture
def page(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(target_module, "TargetCaptureWorker", FakeCaptureWorker)
    monkeypatch.setattr(target_module, "TargetImportPreflightWorker", FakePreflightWorker)
    monkeypatch.setattr(target_module, "TargetImportWorker", FakeImportWorker)
    monkeypatch.setattr(target_module, "CandidateAuditQueueWorker", FakeCandidateQueueWorker)
    monkeypatch.setattr(target_module, "TaskObserverWorker", FakeObserverWorker)
    monkeypatch.setattr(target_module, "UserScreenshotImportWorker", FakeUserScreenshotImportWorker, raising=False)
    monkeypatch.setattr(target_module, "UserScreenshotEvaluationWorker", FakeUserScreenshotEvaluationWorker, raising=False)
    monkeypatch.setattr(target_module, "UserScreenshotTrainingWorker", FakeUserScreenshotTrainingWorker, raising=False)
    monkeypatch.setattr(
        target_module,
        "resolve",
        lambda value: Path(value) if Path(value).is_absolute() else tmp_path / Path(value),
    )
    ctx = SimpleNamespace(cfg=Config())
    widget = target_module.TargetCapturePage(ctx)
    widget.resize(1100, 900)
    widget.show()
    qapp.processEvents()
    yield widget, qapp, tmp_path
    if widget.observer_worker is not None:
        widget.observer_worker.running = False
    widget.close()
    widget.deleteLater()
    qapp.processEvents()


def _process(app: QApplication) -> None:
    for _ in range(4):
        app.processEvents()


def _capture_success(page, tmp_path: Path, label: str = "mail") -> None:
    frame_path = tmp_path / "capture" / "attempt_01" / "frame.png"
    frame_path.parent.mkdir(parents=True)
    assert cv2.imwrite(str(frame_path), np.full((1080, 1920, 3), 40, dtype=np.uint8))
    page.target_combo.setCurrentIndex(page.target_combo.findData(label))
    page._start_capture()
    worker = page.capture_worker
    assert worker is not None
    worker.finish({
        "exit_code": 0,
        "report": {
            "captured": True,
            "stop_reason": "target_observed",
            "capture": {"label": label, "manifest_path": str(tmp_path / "capture" / "corpus" / "manifest.json")},
            "attempts": [{
                "path": str(frame_path),
                "screen_id": label,
                "known": True,
                "confidence": 0.93,
                "semantic_match": True,
                "reason": "template and OCR agree",
                "sources": {"template": 1.0, "ocr": 0.9, "nn": 0.8},
                "candidates": [[label, 0.93]],
                "state_candidates": [{
                    "screen_id": label, "total": 0.93, "template": 1.0,
                    "ocr": 0.9, "ocr_semantic": False, "nn": 0.8,
                    "veto": False, "evidence": [f"tpl:{label}=1.0"],
                }],
                "vetoed": [{
                    "screen_id": "main_menu", "veto": True,
                    "evidence": ["veto:OCR排斥组['背包', '光锥']"],
                }],
                "nn": {
                    "labels": {label: 0.93, "phone_menu": 0.04},
                    "known": True,
                    "ood_score": 0.12,
                    "model_version": "test:model",
                },
                "model": {"ready": True},
                "timing": {"template": 1.0, "ocr": 2.0, "nn": 3.0},
                "elapsed_ms": 12.5,
            }],
        },
    })
    _process(page_qapp(page))


def page_qapp(page) -> QApplication:
    return QApplication.instance()


def _preflight_success(page) -> None:
    page._start_preflight()
    worker = page.preflight_worker
    assert worker is not None
    worker.finish({
        "passed": True,
        "errors": [],
        "corpus": {"duplicate_capture": False, "would_write_capture": True},
        "dataset": {"ready": True},
    })
    _process(page_qapp(page))


def test_page_lists_targets_and_starts_safe(page):
    widget, app, _ = page
    labels = [widget.target_combo.itemData(i) for i in range(widget.target_combo.count())]

    assert labels == [
        "login", "main_menu", "daily_training", "daily_reward", "mail", "sign_in", "guide_page",
    ]
    assert widget.select_target("daily_reward") is True
    assert widget.select_target("mail") is True
    assert widget.select_target("sign_in") is True
    assert widget.btn_import.isEnabled() is False
    assert "只截图" in widget.safety_title.text()
    assert "不发送键鼠输入" in widget.safety_title.text()


def test_select_target_chooses_guide_page_and_rejects_unknown(page):
    widget, app, tmp_path = page

    assert widget.select_target("guide_page") is True
    assert widget.target_combo.currentData() == "guide_page"
    assert "禁用" in widget.paths_label.text()
    assert widget.select_target("missing") is False
    assert widget.target_combo.currentData() == "guide_page"


def test_guide_page_selection_passes_label_and_disables_import_paths(page):
    widget, app, tmp_path = page
    widget.target_combo.setCurrentIndex(widget.target_combo.findData("guide_page"))
    widget.out_dir_edit.setText(str(tmp_path / "guide_capture"))

    assert "禁用" in widget.paths_label.text()
    assert "不计入目标语料覆盖" in widget.paths_label.text()
    widget._start_capture()

    assert widget.capture_worker.label == "guide_page"
    assert widget.capture_worker.out_dir == str(tmp_path / "guide_capture")
    assert "不发送键鼠输入" in widget.safety_title.text()


def test_guide_page_capture_is_readonly_and_not_importable(page):
    widget, app, tmp_path = page
    _capture_success(widget, tmp_path, label="guide_page")

    assert widget.capture_report["captured"] is True
    assert widget.captured_label == "guide_page"
    assert widget.btn_preflight.isEnabled() is False
    assert widget.btn_import.isEnabled() is False
    assert "不导入目标语料" in widget.status_label.text()

    widget._start_preflight()
    widget._start_import()
    assert widget.preflight_worker is None
    assert widget.import_worker is None


def test_candidate_audit_queue_action_is_separate_from_import(page):
    widget, app, tmp_path = page
    _capture_success(widget, tmp_path, label="mail")
    widget.out_dir_edit.setText(str(tmp_path / "capture"))

    assert widget.btn_candidate_queue.isEnabled() is True
    widget._start_candidate_queue()
    worker = widget.candidate_worker
    assert worker is not None
    assert worker.label == "mail"
    assert worker.capture_report_path == str(tmp_path / "capture" / "target_capture_report.json")
    assert worker.audit_report_path == str(tmp_path / "capture" / "candidate_audit" / "report.json")
    assert worker.queue_dir == str(tmp_path / "capture" / "candidate_review")
    worker.finish({
        "audit": {"counts": {"mail": {"strong": 1, "semantic_only": 0, "rejected": 0}}},
        "queue": {"queued": 1, "pending_review": 1},
        "queue_error": "",
    })
    _process(app)

    assert widget.candidate_result["queue"]["queued"] == 1
    assert "待复核 1" in widget.candidate_status_label.text()
    assert widget.imported is False
    assert widget.preflight_worker is None
    assert widget.import_worker is None


def test_guide_page_disables_candidate_queue_action(page):
    widget, app, tmp_path = page
    _capture_success(widget, tmp_path, label="guide_page")

    assert widget.btn_candidate_queue.isEnabled() is False
    widget._start_candidate_queue()
    assert widget.candidate_worker is None


def test_capture_start_passes_parameters_and_disables_controls(page):
    widget, app, tmp_path = page
    widget.target_combo.setCurrentIndex(widget.target_combo.findData("daily_training"))
    widget.attempts_spin.setValue(3)
    widget.interval_spin.setValue(1.5)
    widget.static_frame_spin.setValue(5)
    widget.background_check.setChecked(False)
    widget.out_dir_edit.setText(str(tmp_path / "capture"))

    widget._start_capture()
    worker = widget.capture_worker

    assert worker is not None
    assert worker.label == "daily_training"
    assert worker.max_attempts == 3
    assert worker.interval_seconds == 1.5
    assert worker.static_frame_limit == 5
    assert worker.background is False
    assert worker.out_dir == str(tmp_path / "capture")
    assert widget.btn_capture.isEnabled() is False
    assert widget.target_combo.isEnabled() is False
    assert widget.progress.isVisible() is True


def test_capture_progress_updates_bar_status_and_preview(page):
    widget, app, tmp_path = page
    image = tmp_path / "progress.png"
    assert cv2.imwrite(str(image), np.full((1080, 1920, 3), 40, dtype=np.uint8))
    widget.attempts_spin.setValue(4)
    widget.static_frame_spin.setValue(3)
    widget._start_capture()

    widget.capture_worker.progress.emit({
        "attempt": 2,
        "max_attempts": 4,
        "screen_id": "unknown",
        "known": False,
        "confidence": 0.3645,
        "duplicate_frames": 1,
        "static_frame_limit": 3,
        "path": str(image),
    })
    _process(app)

    assert widget.progress.value() == 2
    assert widget.progress.maximum() == 4
    assert "2/4" in widget.status_label.text()
    assert "重复帧=1/3" in widget.status_label.text()
    assert widget.preview.pixmap() is not None


def test_stop_capture_requests_worker_stop(page):
    widget, app, tmp_path = page
    widget._start_capture()

    assert widget.btn_stop.isEnabled() is True
    widget._stop_capture()

    assert widget.capture_worker.stopped is True
    assert widget.btn_stop.isEnabled() is False
    assert "正在停止" in widget.status_label.text()


def test_cancelled_capture_keeps_import_disabled(page):
    widget, app, tmp_path = page
    widget._start_capture()
    widget.capture_worker.finish({
        "exit_code": 1,
        "report": {
            "captured": False,
            "cancelled": True,
            "stop_reason": "cancelled",
            "attempts": [],
        },
    })
    _process(app)

    assert widget.btn_import.isEnabled() is False
    assert widget.btn_capture.isEnabled() is True
    assert "采集已停止" in widget.status_label.text()


def test_capture_success_requires_preflight_and_shows_preview(page):
    widget, app, tmp_path = page
    _capture_success(widget, tmp_path)

    assert widget.capture_report["captured"] is True
    assert widget.captured_label == "mail"
    assert widget.btn_preflight.isEnabled() is True
    assert widget.btn_import.isEnabled() is False
    assert widget.summary["captured"].text() == "是"
    assert widget.summary["screen_id"].text() == "mail"
    assert widget.summary["nn_known"].text() == "True"
    assert widget.summary["ood"].text() == "0.1200"
    assert widget.summary["model"].text() == "test:model"
    assert "mail=0.930" in widget.nn_detail_label.text()
    assert "nn=0.800" in widget.nn_detail_label.text()
    assert "main_menu" in widget.veto_label.text()
    assert "OCR排斥组" in widget.veto_label.text()
    assert widget.preview.pixmap() is not None


def test_preflight_start_passes_paths_and_disables_controls(page):
    widget, app, tmp_path = page
    _capture_success(widget, tmp_path)

    widget._start_preflight()
    worker = widget.preflight_worker

    assert worker is not None
    assert worker.label == "mail"
    assert worker.source_report_path == str(tmp_path / "data/reports/gui_target_capture/target_capture_report.json")
    assert worker.corpus_dir == str(tmp_path / "data/real_frames")
    assert worker.dataset_dir == str(tmp_path / "data/dataset_real_mail")
    assert widget.btn_capture.isEnabled() is False
    assert widget.btn_preflight.isEnabled() is False
    assert widget.btn_import.isEnabled() is False


def test_preflight_success_enables_import(page):
    widget, app, tmp_path = page
    _capture_success(widget, tmp_path)

    _preflight_success(widget)

    assert widget.preflight_result["passed"] is True
    assert widget.btn_import.isEnabled() is True
    assert "预检：通过" in widget.preflight_label.text()


def test_preflight_failure_keeps_import_disabled(page):
    widget, app, tmp_path = page
    _capture_success(widget, tmp_path)
    widget._start_preflight()
    widget.preflight_worker.finish({
        "passed": False,
        "errors": ["FileExistsError: dataset not empty"],
        "corpus": {"duplicate_capture": False, "would_write_capture": True},
        "dataset": {"ready": False},
    })
    _process(app)

    assert widget.btn_import.isEnabled() is False
    assert "预检：失败" in widget.preflight_label.text()
    assert "dataset not empty" in widget.preflight_label.text()


def test_preflight_exception_recovers_controls(page):
    widget, app, tmp_path = page
    _capture_success(widget, tmp_path)
    widget._start_preflight()
    widget.preflight_worker.fail("RuntimeError: preflight failed")
    _process(app)

    assert widget.btn_preflight.isEnabled() is True
    assert widget.btn_import.isEnabled() is False
    assert "preflight failed" in widget.preflight_label.text()


def test_import_before_preflight_does_not_start_worker(page):
    widget, app, tmp_path = page
    _capture_success(widget, tmp_path)

    widget._start_import()

    assert widget.import_worker is None
    assert widget.btn_import.isEnabled() is False


def test_capture_miss_keeps_import_disabled(page):
    widget, app, tmp_path = page
    widget._start_capture()
    widget.capture_worker.finish({
        "exit_code": 1,
        "report": {
            "captured": False,
            "stop_reason": "attempt_limit",
            "attempts": [{
                "path": "",
                "screen_id": "battle",
                "known": False,
                "confidence": 0.48,
                "semantic_match": False,
                "elapsed_ms": 10.0,
            }],
        },
    })
    _process(app)

    assert widget.btn_import.isEnabled() is False
    assert widget.btn_capture.isEnabled() is True
    assert widget.summary["nn_known"].text() == "—"
    assert widget.summary["ood"].text() == "—"
    assert "未采集到目标" in widget.status_label.text()


def test_capture_failure_recovers_controls(page):
    widget, app, _ = page
    widget._start_capture()
    widget.capture_worker.fail("RuntimeError: window missing")
    _process(app)

    assert widget.btn_capture.isEnabled() is True
    assert widget.btn_import.isEnabled() is False
    assert "window missing" in widget.status_label.text()


def test_import_start_uses_captured_label_and_paths(page):
    widget, app, tmp_path = page
    _capture_success(widget, tmp_path)
    _preflight_success(widget)

    widget._start_import()
    worker = widget.import_worker

    assert worker is not None
    assert worker.label == "mail"
    assert worker.source_report_path == str(tmp_path / "data/reports/gui_target_capture/target_capture_report.json")
    assert worker.corpus_dir == str(tmp_path / "data/real_frames")
    assert worker.jsonl_path == str(tmp_path / "data/real_mail.jsonl")
    assert worker.dataset_dir == str(tmp_path / "data/dataset_real_mail")
    assert worker.out_report_path == str(tmp_path / "data/real_mail_import.json")
    assert widget.btn_capture.isEnabled() is False
    assert widget.btn_import.isEnabled() is False


def test_import_success_disables_repeat(page):
    widget, app, tmp_path = page
    _capture_success(widget, tmp_path)
    _preflight_success(widget)
    widget._start_import()
    widget.import_worker.finish({
        "dataset": {"imported": 1, "out": str(tmp_path / "dataset")},
        "capture": {"manifest_path": str(tmp_path / "corpus/manifest.json")},
    })
    _process(app)

    assert widget.imported is True
    assert widget.btn_import.isEnabled() is False
    assert widget.btn_capture.isEnabled() is True
    assert "新增 1 张训练图" in widget.status_label.text()


def test_import_failure_allows_retry(page):
    widget, app, tmp_path = page
    _capture_success(widget, tmp_path)
    _preflight_success(widget)
    widget._start_import()
    widget.import_worker.fail("ValueError: bad report")
    _process(app)

    assert widget.imported is False
    assert widget.btn_import.isEnabled() is True
    assert "bad report" in widget.import_status_label.text()


def test_nonempty_dataset_preflight_blocks_import(page):
    widget, app, tmp_path = page
    _capture_success(widget, tmp_path)
    dataset = tmp_path / "data/dataset_real_mail"
    dataset.mkdir(parents=True)
    (dataset / "keep.txt").write_text("keep", encoding="utf-8")
    widget._start_preflight()
    widget.preflight_worker.finish({
        "passed": False,
        "errors": ["FileExistsError: dataset not empty"],
        "corpus": {"duplicate_capture": False, "would_write_capture": True},
        "dataset": {"ready": False},
    })
    _process(app)

    widget._start_import()

    assert widget.import_worker is None
    assert widget.btn_import.isEnabled() is False
    assert "dataset not empty" in widget.preflight_label.text()


def test_target_change_resets_capture_and_preflight(page):
    widget, app, tmp_path = page
    _capture_success(widget, tmp_path)
    _preflight_success(widget)

    widget.target_combo.setCurrentIndex(widget.target_combo.findData("login"))

    assert widget.capture_report is None
    assert widget.preflight_result is None
    assert widget.captured_label == ""
    assert widget.btn_import.isEnabled() is False


def test_observer_start_passes_parameters_and_disables_controls(page):
    widget, app, tmp_path = page
    widget.observer_task_combo.setCurrentIndex(widget.observer_task_combo.findData("chest"))
    widget.observer_attempts_spin.setValue(4)
    widget.observer_interval_spin.setValue(0.5)
    widget.observer_background_check.setChecked(False)
    widget.observer_out_dir_edit.setText(str(tmp_path / "observer"))

    widget._start_observer()
    worker = widget.observer_worker

    assert worker is not None
    assert worker.task_id == "chest"
    assert worker.max_attempts == 4
    assert worker.interval_seconds == 0.5
    assert worker.background is False
    assert worker.out_dir == str(tmp_path / "observer")
    assert widget.btn_observer_start.isEnabled() is False
    assert widget.btn_capture.isEnabled() is False
    assert widget.observer_progress.isVisible() is True


def test_observer_stop_requests_worker_stop(page):
    widget, app, tmp_path = page
    widget._start_observer()

    assert widget.btn_observer_stop.isEnabled() is True
    widget._stop_observer()

    assert widget.observer_worker.stopped is True
    assert widget.btn_observer_stop.isEnabled() is False
    assert "正在停止" in widget.observer_status_label.text()


def test_observer_complete_renders_summary(page):
    widget, app, tmp_path = page
    widget._start_observer()
    widget.observer_worker.finish({
        "complete": True,
        "stop_reason": "completed",
        "report_path": str(tmp_path / "observer" / "task_observation_report.json"),
        "aggregate": {
            "screen_id": "main_menu",
            "progress": {"mail_claimed": True},
            "required_completed": 3,
            "required_total": 3,
            "subgoals": [
                {"name": "回到主界面", "done": True},
                {"name": "领取邮件", "done": True},
                {"name": "收尾", "done": True},
            ],
        },
    })
    _process(app)

    assert widget.observer_summary["complete"].text() == "True"
    assert widget.observer_summary["required"].text() == "3/3"
    assert widget.observer_summary["stop_reason"].text() == "completed"
    assert "领取邮件" in widget.observer_detail_label.text()
    assert "任务观察完成" in widget.observer_status_label.text()


def test_observer_incomplete_renders_stop_reason(page):
    widget, app, tmp_path = page
    widget._start_observer()
    widget.observer_worker.finish({
        "complete": False,
        "stop_reason": "attempt_limit",
        "report_path": str(tmp_path / "observer" / "task_observation_report.json"),
        "aggregate": {
            "screen_id": "main_menu",
            "progress": {},
            "required_completed": 1,
            "required_total": 10,
            "subgoals": [{"name": "回到主界面", "done": True}],
        },
    })
    _process(app)

    assert widget.observer_summary["complete"].text() == "False"
    assert widget.observer_summary["required"].text() == "1/10"
    assert widget.observer_summary["stop_reason"].text() == "attempt_limit"
    assert widget.observer_suggestion_events_label.text() == "建议明细：—"
    assert "attempt_limit" in widget.observer_status_label.text()


def test_observer_renders_light_cone_detail_suggestion(page):
    widget, app, tmp_path = page
    widget._start_observer()
    widget.observer_worker.finish({
        "complete": False,
        "stop_reason": "attempt_limit",
        "report_path": str(tmp_path / "observer" / "task_observation_report.json"),
        "aggregate": {
            "screen_id": "light_cone_detail",
            "progress": {},
            "required_completed": 0,
            "required_total": 10,
            "subgoals": [],
        },
        "frames": [{
            "suggestion": {
                "kind": "return_to_task",
                "message": "当前为光锥详情，请手动返回手机或背包后继续任务。",
                "input_sent": False,
            },
        }],
    })
    _process(app)

    assert "光锥详情" in widget.observer_suggestion_label.text()
    assert "手动返回" in widget.observer_suggestion_label.text()


def test_observer_summary_counts_suggestion_events(page):
    widget, app, tmp_path = page
    widget._start_observer()
    widget.observer_worker.finish({
        "complete": False,
        "stop_reason": "attempt_limit",
        "report_path": str(tmp_path / "observer" / "task_observation_report.json"),
        "aggregate": {
            "screen_id": "main_menu",
            "progress": {},
            "required_completed": 0,
            "required_total": 10,
            "subgoals": [],
        },
        "frames": [],
        "timeline": [
            {"attempt": 1, "kind": "suggestion_raised", "message": "打开建议"},
            {"attempt": 2, "kind": "suggestion_raised", "message": "再次打开"},
            {"attempt": 3, "kind": "suggestion_changed", "message": "建议变化"},
            {"attempt": 4, "kind": "suggestion_cleared", "message": "建议消失"},
        ],
    })
    _process(app)

    assert widget.observer_summary["suggestions"].text() == "出现2｜消失1｜变化1"
    assert "#1 suggestion_raised：打开建议" in widget.observer_suggestion_events_label.text()
    assert "#4 suggestion_cleared：建议消失" in widget.observer_suggestion_events_label.text()


def test_observer_suggestion_details_are_bounded(page):
    widget, app, tmp_path = page
    widget._start_observer()
    widget.observer_worker.finish({
        "complete": False,
        "stop_reason": "attempt_limit",
        "report_path": str(tmp_path / "observer" / "task_observation_report.json"),
        "aggregate": {
            "screen_id": "main_menu",
            "progress": {},
            "required_completed": 0,
            "required_total": 10,
            "subgoals": [],
        },
        "frames": [],
        "timeline": [
            {"attempt": index, "kind": "suggestion_raised", "message": f"建议{index}"}
            for index in range(1, 9)
        ],
    })
    _process(app)

    text = widget.observer_suggestion_events_label.text()
    assert "#6 suggestion_raised" in text
    assert "#7 suggestion_raised" not in text
    assert "…共 8 条" in text


def test_observer_failure_recovers_controls(page):
    widget, app, tmp_path = page
    widget._start_observer()
    widget.observer_worker.fail("RuntimeError: observer failed")
    _process(app)

    assert widget.btn_observer_start.isEnabled() is True
    assert widget.btn_capture.isEnabled() is True
    assert "observer failed" in widget.observer_status_label.text()


def test_observer_busy_blocks_target_capture(page):
    widget, app, tmp_path = page
    widget._start_observer()

    widget._start_capture()

    assert widget.capture_worker is None
    assert widget.btn_capture.isEnabled() is False


def test_user_screenshot_import_requires_all_confirmations(page):
    widget, app, tmp_path = page

    widget._start_user_import()
    assert widget.user_import_worker is None
    assert "选择截图" in widget.user_import_status_label.text()

    image = tmp_path / "mail.png"
    assert cv2.imwrite(str(image), np.full((720, 1280, 3), 40, dtype=np.uint8))
    widget.user_image_paths = [image]
    widget._start_user_import()
    assert "来源声明" in widget.user_import_status_label.text()

    widget.user_provenance_edit.setText("用户手动提供邮件截图")
    widget._start_user_import()
    assert "确认真实截图声明" in widget.user_import_status_label.text()

    widget.user_real_confirm_check.setChecked(True)
    widget._start_user_import()
    assert widget.user_import_worker is not None


def test_user_screenshot_file_picker_populates_paths(page, monkeypatch, tmp_path):
    widget, app, _ = page
    first = tmp_path / "mail_1.png"
    second = tmp_path / "mail_2.png"
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    monkeypatch.setattr(
        target_module.QFileDialog,
        "getOpenFileNames",
        lambda *args, **kwargs: ([str(first), str(second)], "PNG (*.png)"),
    )

    widget._choose_user_images()

    assert widget.user_image_paths == [first, second]
    assert str(first) in widget.user_images_edit.text()
    assert str(second) in widget.user_images_edit.text()


def test_user_screenshot_import_passes_paths_and_disables_controls(page):
    widget, app, tmp_path = page
    image = tmp_path / "mail.png"
    assert cv2.imwrite(str(image), np.full((720, 1280, 3), 40, dtype=np.uint8))
    widget.user_image_paths = [image]
    widget.user_provenance_edit.setText("用户手动提供邮件截图")
    widget.user_real_confirm_check.setChecked(True)
    widget.user_import_root_edit.setText(str(tmp_path / "imports"))
    widget.user_label_combo.setCurrentIndex(widget.user_label_combo.findData("mail"))

    widget._start_user_import()
    worker = widget.user_import_worker

    assert worker is not None
    assert worker.image_paths == [str(image)]
    assert worker.label == "mail"
    assert worker.provenance == "用户手动提供邮件截图"
    assert worker.corpus_dir == str(tmp_path / "imports/mail/batch_001/corpus")
    assert worker.jsonl_path == str(tmp_path / "imports/mail/batch_001/labels.jsonl")
    assert worker.dataset_dir == str(tmp_path / "imports/mail/batch_001/dataset")
    assert worker.out_report_path == str(tmp_path / "imports/mail/batch_001/import_report.json")
    assert widget.btn_user_import.isEnabled() is False
    assert widget.btn_capture.isEnabled() is False


def test_user_batch_name_updates_paths_and_blocks_invalid(page):
    widget, app, tmp_path = page
    widget.user_import_root_edit.setText(str(tmp_path / "imports"))
    widget.user_batch_edit.setText("batch_002")
    widget._update_user_import_paths()

    assert widget._user_import_paths()["corpus_dir"] == tmp_path / "imports/mail/batch_002/corpus"
    assert "batch_002" in widget.user_import_paths_label.text()

    image = tmp_path / "mail.png"
    assert cv2.imwrite(str(image), np.full((720, 1280, 3), 40, dtype=np.uint8))
    widget.user_image_paths = [image]
    widget.user_provenance_edit.setText("用户手动提供邮件截图")
    widget.user_real_confirm_check.setChecked(True)
    widget.user_batch_edit.setText("../escape")
    widget._start_user_import()

    assert widget.user_import_worker is None
    assert "批次名" in widget.user_import_status_label.text()


def test_user_screenshot_import_success_and_failure_states(page):
    widget, app, tmp_path = page
    image = tmp_path / "mail.png"
    assert cv2.imwrite(str(image), np.full((720, 1280, 3), 40, dtype=np.uint8))
    widget.user_image_paths = [image]
    widget.user_provenance_edit.setText("用户手动提供邮件截图")
    widget.user_real_confirm_check.setChecked(True)
    widget._start_user_import()
    widget.user_import_worker.finish({
        "mode": "user_provided_screenshot_import",
        "fixture": False,
        "imported": 2,
        "dataset": {"dataset_check": {"loadable": True}},
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "model_trained": False,
        "coverage_counted": False,
    })
    _process(app)

    assert "导入完成" in widget.user_import_status_label.text()
    assert "2 张" in widget.user_import_status_label.text()
    assert widget.btn_user_import.isEnabled() is True

    widget._start_user_import()
    widget.user_import_worker.fail("ValueError: bad image")
    _process(app)

    assert "bad image" in widget.user_import_status_label.text()
    assert widget.btn_user_import.isEnabled() is True


def test_user_screenshot_worker_forwards_to_importer(monkeypatch, tmp_path):
    from astralpilot.gui.workers import UserScreenshotImportWorker

    calls = []

    def fake_import(image_paths, **kwargs):
        calls.append((image_paths, kwargs))
        return {"mode": "user_provided_screenshot_import"}

    monkeypatch.setattr("scripts.import_user_screenshots.import_user_screenshots", fake_import)
    worker = UserScreenshotImportWorker(
        [tmp_path / "mail.png"],
        label="mail",
        provenance="用户提供",
        corpus_dir=tmp_path / "corpus",
        jsonl_path=tmp_path / "labels.jsonl",
        dataset_dir=tmp_path / "dataset",
        out_report_path=tmp_path / "report.json",
    )
    results = []
    worker.done.connect(results.append)

    worker.run()

    assert calls[0][1]["label"] == "mail"
    assert calls[0][1]["provenance"] == "用户提供"
    assert calls[0][1]["fixture"] is False
    assert results == [{"mode": "user_provided_screenshot_import"}]


def test_user_screenshot_evaluation_rejects_invalid_threshold(page):
    widget, app, tmp_path = page
    widget.user_evaluation_threshold_edit.setText("nan")
    widget._start_user_evaluation()

    assert widget.user_evaluation_worker is None
    assert "0 到 1" in widget.user_evaluation_status_label.text()


def test_user_screenshot_evaluation_passes_paths_and_disables_controls(page):
    widget, app, tmp_path = page
    widget.user_import_root_edit.setText(str(tmp_path / "imports"))
    widget.user_evaluation_out_edit.setText(str(tmp_path / "evaluation.json"))
    widget.user_evaluation_threshold_edit.setText("0.95")

    widget._start_user_evaluation()
    worker = widget.user_evaluation_worker

    assert worker is not None
    assert worker.import_root == str(tmp_path / "imports")
    assert worker.out_path == str(tmp_path / "evaluation.json")
    assert worker.min_known_rate == 0.95
    assert widget.btn_user_evaluation.isEnabled() is False
    assert widget.btn_user_import.isEnabled() is False


def test_user_screenshot_evaluation_zero_batches_and_failure_states(page):
    widget, app, tmp_path = page
    widget._start_user_evaluation()
    widget.user_evaluation_worker.finish({
        "mode": "user_screenshot_import_evaluation",
        "status": "no_user_screenshot_imports",
        "batches_seen": 0,
        "real_samples": 0,
        "min_known_rate": 0.95,
        "evaluation_passed": False,
        "real_evaluation_passed": False,
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "dataset_imported": False,
        "model_trained": False,
        "coverage_counted": False,
        "corpus_created": False,
    })
    _process(app)

    assert "no_user_screenshot_imports" in widget.user_evaluation_status_label.text()
    assert widget.btn_user_evaluation.isEnabled() is True

    widget._start_user_evaluation()
    widget.user_evaluation_worker.fail("RuntimeError: evaluation failed")
    _process(app)

    assert "evaluation failed" in widget.user_evaluation_status_label.text()
    assert widget.btn_user_evaluation.isEnabled() is True


def test_user_screenshot_evaluation_worker_forwards_to_evaluator(monkeypatch, tmp_path):
    from astralpilot.gui.workers import UserScreenshotEvaluationWorker

    calls = []

    def fake_evaluate(*args, **kwargs):
        calls.append((args, kwargs))
        return {"mode": "user_screenshot_import_evaluation"}

    monkeypatch.setattr("scripts.evaluate_user_screenshot_imports.evaluate_user_imports", fake_evaluate)
    worker = UserScreenshotEvaluationWorker(
        tmp_path / "imports",
        out_path=tmp_path / "evaluation.json",
        min_known_rate=0.95,
    )
    results = []
    worker.done.connect(results.append)

    worker.run()

    assert calls[0][1]["min_known_rate"] == 0.95
    assert results == [{"mode": "user_screenshot_import_evaluation"}]


def test_user_training_requires_paths_and_valid_epochs(page):
    widget, app, tmp_path = page
    widget.user_training_root_edit.setText("")
    widget._start_user_training()
    assert widget.user_training_worker is None
    assert "根目录" in widget.user_training_status_label.text()

    widget.user_training_root_edit.setText(str(tmp_path))
    widget.user_training_epochs_spin.setRange(0, 100)
    widget.user_training_epochs_spin.setValue(0)
    widget._start_user_training()
    assert widget.user_training_worker is None
    assert "轮数" in widget.user_training_status_label.text()


def test_user_training_passes_paths_and_disables_controls(page):
    widget, app, tmp_path = page
    widget.user_training_root_edit.setText(str(tmp_path))
    widget.user_training_build_edit.setText(str(tmp_path / "build.json"))
    widget.user_training_evaluation_edit.setText(str(tmp_path / "evaluation.json"))
    widget.user_training_model_edit.setText(str(tmp_path / "model"))
    widget.user_training_out_edit.setText(str(tmp_path / "training.json"))
    widget.user_training_epochs_spin.setValue(7)
    widget.user_training_device_combo.setCurrentIndex(widget.user_training_device_combo.findData("cpu"))

    widget._start_user_training()
    worker = widget.user_training_worker

    assert worker is not None
    assert worker.root == str(tmp_path)
    assert worker.dataset_build_report == str(tmp_path / "build.json")
    assert worker.evaluation_report == str(tmp_path / "evaluation.json")
    assert worker.model_dir == str(tmp_path / "model")
    assert worker.out_report == str(tmp_path / "training.json")
    assert worker.epochs == 7
    assert worker.device == "cpu"
    assert widget.btn_user_training.isEnabled() is False
    assert widget.btn_user_evaluation.isEnabled() is False


def test_user_training_blocked_and_trained_states(page):
    widget, app, tmp_path = page
    widget.user_training_root_edit.setText(str(tmp_path))
    widget._start_user_training()
    widget.user_training_worker.finish({
        "mode": "user_screenshot_controlled_training",
        "status": "preflight_blocked",
        "model_trained": False,
        "model_path": None,
        "preflight": {"blocking_checks": ["real_independent_corpus"]},
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "dataset_imported": False,
        "coverage_counted": False,
    })
    _process(app)
    assert "preflight_blocked" in widget.user_training_status_label.text()
    assert "real_independent_corpus" in widget.user_training_status_label.text()
    assert widget.btn_user_training.isEnabled() is True

    widget._start_user_training()
    widget.user_training_worker.finish({
        "mode": "user_screenshot_controlled_training",
        "status": "trained",
        "model_trained": True,
        "model_path": str(tmp_path / "model"),
        "preflight": {"blocking_checks": []},
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "dataset_imported": False,
        "coverage_counted": False,
    })
    _process(app)
    assert "训练完成" in widget.user_training_status_label.text()
    assert str(tmp_path / "model") in widget.user_training_status_label.text()


def test_user_training_worker_forwards_to_controlled_trainer(monkeypatch, tmp_path):
    from astralpilot.gui.workers import UserScreenshotTrainingWorker

    calls = []

    def fake_train(*args, **kwargs):
        calls.append((args, kwargs))
        return {"mode": "user_screenshot_controlled_training"}

    monkeypatch.setattr("scripts.train_user_screenshot_model.train_user_screenshot_model", fake_train)
    worker = UserScreenshotTrainingWorker(
        tmp_path,
        dataset_build_report=tmp_path / "build.json",
        evaluation_report=tmp_path / "evaluation.json",
        model_dir=tmp_path / "model",
        out_report=tmp_path / "training.json",
        epochs=4,
        device="cpu",
    )
    results = []
    worker.done.connect(results.append)

    worker.run()

    assert calls[0][1]["epochs"] == 4
    assert calls[0][1]["device"] == "cpu"
    assert calls[0][1]["model_dir"] == str(tmp_path / "model")
    assert results == [{"mode": "user_screenshot_controlled_training"}]
