from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest

pytest.importorskip("PySide6", reason="GUI extra is not installed")
pytest.importorskip("qfluentwidgets", reason="GUI extra is not installed")

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from astralpilot.core.config import Config
from astralpilot.gui.app import _register_cjk_fonts
from astralpilot.gui.bridge import BusBridge
from astralpilot.gui.pages import labeling as labeling_module
from astralpilot.gui.pages.labeling import LabelingPage
from astralpilot.memory.experience import ExperienceStore, LabelRecord
from scripts import capture_real_checklist, capture_real_frame


class FakeRealModePreflightWorker(QObject):
    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self, cfg, parent=None, out_dir=None, *, wait_seconds=0.0,
        interval_seconds=0.5, capture_attempt_limit=1,
    ):
        super().__init__(parent)
        self.cfg = cfg
        self.out_dir = out_dir
        self.wait_seconds = wait_seconds
        self.interval_seconds = interval_seconds
        self.capture_attempt_limit = capture_attempt_limit
        self.running = False

    def start(self):
        self.running = True

    def isRunning(self):
        return self.running

    def finish(self, report):
        self.running = False
        self.done.emit(report)

    def fail(self, message):
        self.running = False
        self.failed.emit(message)


class FakeCoverageAuditWorker(QObject):
    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, corpus_dir, checklist_path, report_path=None, parent=None):
        super().__init__(parent)
        self.corpus_dir = corpus_dir
        self.checklist_path = checklist_path
        self.report_path = report_path
        self.running = False

    def start(self):
        self.running = True

    def isRunning(self):
        return self.running

    def finish(self, report):
        self.running = False
        self.done.emit(report)

    def fail(self, message):
        self.running = False
        self.failed.emit(message)


class FakeChecklistCaptureWorker(QObject):
    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, out_dir, label, note="", parent=None):
        super().__init__(parent)
        self.out_dir = out_dir
        self.label = label
        self.note = note
        self.running = False

    def start(self):
        self.running = True

    def isRunning(self):
        return self.running

    def finish(self, report):
        self.running = False
        self.done.emit(report)

    def fail(self, message):
        self.running = False
        self.failed.emit(message)


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _register_cjk_fonts()
    app.setFont(QFont("Microsoft YaHei", 10))
    yield app
    app.quit()
    app.processEvents()


@pytest.fixture
def labeling_page(qapp, tmp_path, monkeypatch):
    graph = SimpleNamespace(
        ids=lambda: ["assign", "battle", "phone_menu", "unknown"],
        nodes={},
    )
    store = Mock()
    store.label_stats.return_value = {"total": 0, "pending": 0, "per_kind": {}}
    ctx = SimpleNamespace(
        graph=graph,
        store=store,
        cfg=Config(),
        unknown_frames_dir=lambda: tmp_path,
    )
    monkeypatch.setattr(labeling_module, "ChecklistCaptureWorker", FakeChecklistCaptureWorker)
    monkeypatch.setattr(labeling_module, "RealModePreflightWorker", FakeRealModePreflightWorker)
    monkeypatch.setattr(labeling_module, "CoverageAuditWorker", FakeCoverageAuditWorker)
    page = LabelingPage(ctx, BusBridge())
    page.resize(1100, 800)
    page.show()
    qapp.processEvents()
    yield page, tmp_path, qapp
    page.close()
    page.deleteLater()
    qapp.processEvents()


def _preflight_report() -> dict:
    return {
        "path": "D:/xiix/data/reports/iteration24_real_perception_offline/1795490526241396900/before.png",
        "sha256": "a" * 64,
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


def _preflight_audit_report(**overrides) -> dict:
    report = {
        "schema_version": 1,
        "window_found": True,
        "capture_succeeded": True,
        "attempts": [{"window_found": False}, {"window_found": True}],
        "capture_attempts": [{"succeeded": True, "width": 1920, "height": 1080}],
        "elapsed_ms": 12.34,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    }
    report.update(overrides)
    return report


def _complete_preflight(page, app) -> FakeRealModePreflightWorker:
    QTest.mouseClick(page.btn_checklist_preflight, Qt.LeftButton)
    app.processEvents()
    worker = page.preflight_worker
    assert isinstance(worker, FakeRealModePreflightWorker)
    worker.finish(_preflight_report())
    app.processEvents()
    return worker


def _coverage_report() -> dict:
    labels = ["login", "main_menu", "world", "map", "daily_training", "mail"]
    return {
        "schema_version": 1,
        "targets_total": 6,
        "targets_covered": 0,
        "fixture_unique_frames": 2,
        "confirmed_gui_unique_frames": 2,
        "error_count": 0,
        "targets": [
            {
                "label": label,
                "note": f"画面 {label}",
                "real_unique_frames": 0,
                "fixture_unique_frames": 1 if label in ("login", "world") else 0,
                "confirmed_gui_frames": 1 if label in ("login", "world") else 0,
                "missing": 1,
            }
            for label in labels
        ],
    }


@pytest.fixture
def checked_labeling_page(labeling_page):
    page, root, app = labeling_page
    _complete_preflight(page, app)
    return page, root, app


def _add_frame(root: Path, sidecar: dict | None = None) -> Path:
    source = Path(
        "D:/xiix/data/reports/iteration24_real_perception_offline/"
        "1795490526241396900/before.png"
    )
    target = root / "reject_test.png"
    shutil.copyfile(source, target)
    if sidecar is not None:
        target.with_suffix(".json").write_text(
            json.dumps(sidecar, ensure_ascii=False), encoding="utf-8",
        )
    return target


def _add_named_frame(root: Path, name: str, sidecar: dict | None = None) -> Path:
    source = Path(
        "D:/xiix/data/reports/iteration24_real_perception_offline/"
        "1795490526241396900/before.png"
    )
    target = root / name
    shutil.copyfile(source, target)
    if sidecar is not None:
        target.with_suffix(".json").write_text(
            json.dumps(sidecar, ensure_ascii=False), encoding="utf-8",
        )
    return target


def _select_first(page) -> None:
    assert page.thumbs.count() == 1
    page._on_select(page.thumbs.item(0))


def test_labeling_selection_shows_evidence_and_prefills_primary(labeling_page) -> None:
    page, root, _ = labeling_page
    _add_frame(root, {
        "primary": "battle",
        "confidence": 1.0,
        "known": True,
        "candidate_labels": ["unknown", "phone_menu", "battle"],
        "nn": {
            "known": False,
            "ood_score": 0.4862,
            "model_version": "onnx:uinet",
        },
        "model": {"backend": "onnx"},
        "gate": "识别门禁拒绝：nn_known=False",
    })
    page.refresh()

    _select_first(page)

    assert page.screen_combo.currentText() == "battle"
    evidence = page.evidence_label.text()
    assert "界面=battle" in evidence
    assert "AI 熟悉=False" in evidence
    assert "陌生度=0.4862" in evidence
    assert "模型=onnx:uinet" in evidence
    assert "unknown, phone_menu, battle" in evidence


def test_labeling_selection_without_sidecar_is_visible(labeling_page) -> None:
    page, root, _ = labeling_page
    _add_frame(root)
    page.refresh()

    _select_first(page)

    assert page.screen_combo.currentText() == "assign"
    assert page.evidence_label.text() == "没有识别详情（普通待标注画面）"


def test_labeling_selection_reports_malformed_sidecar(labeling_page) -> None:
    page, root, _ = labeling_page
    frame = _add_frame(root)
    frame.with_suffix(".json").write_text("{broken", encoding="utf-8")
    page.refresh()

    _select_first(page)

    assert "识别详情读取失败" in page.evidence_label.text()
    assert page.big._img is not None


def test_source_filter_separates_checklist_rejected_and_ordinary(labeling_page) -> None:
    page, root, _ = labeling_page
    checklist = _add_named_frame(root, "checklist_login.png", {
        "origin": "checklist_capture", "primary": "login", "candidate_labels": ["login"],
    })
    rejected = _add_named_frame(root, "reject_battle.png", {
        "primary": "battle", "candidate_labels": ["battle"], "gate": "识别门禁拒绝",
    })
    ordinary = _add_named_frame(root, "plain_world.png")
    page.refresh()
    assert page.thumbs.count() == 3
    assert page.source_filter.currentData() == "all"

    page.source_filter.setCurrentIndex(page.source_filter.findData("checklist"))
    assert page.thumbs.count() == 1
    assert Path(page.thumbs.item(0).data(Qt.UserRole)) == checklist
    assert "待标注 1/3 张" in page.stats_label.text()

    page.source_filter.setCurrentIndex(page.source_filter.findData("rejected"))
    assert page.thumbs.count() == 1
    assert Path(page.thumbs.item(0).data(Qt.UserRole)) == rejected

    page.source_filter.setCurrentIndex(page.source_filter.findData("ordinary"))
    assert page.thumbs.count() == 1
    assert Path(page.thumbs.item(0).data(Qt.UserRole)) == ordinary

    page.source_filter.setCurrentIndex(page.source_filter.findData("all"))
    assert page.thumbs.count() == 3


def test_source_filter_shows_empty_state(labeling_page) -> None:
    page, root, _ = labeling_page
    _add_named_frame(root, "plain_world.png")
    page.refresh()
    page.source_filter.setCurrentIndex(page.source_filter.findData("checklist"))
    assert page.thumbs.count() == 0
    assert "待标注 0/1 张" in page.stats_label.text()


def test_saved_frames_restore_from_database_on_page_init(qapp, tmp_path, monkeypatch) -> None:
    frame = _add_named_frame(tmp_path, "saved_world.png")
    store = ExperienceStore(tmp_path / "experience.db")
    store.add_label(LabelRecord(
        frame_path=str(frame), screen_id="world", labels="world", kind="human",
    ))
    graph = SimpleNamespace(ids=lambda: ["world"], nodes={})
    ctx = SimpleNamespace(graph=graph, store=store, unknown_frames_dir=lambda: tmp_path)
    monkeypatch.setattr(labeling_module, "ChecklistCaptureWorker", FakeChecklistCaptureWorker)
    page = LabelingPage(ctx, BusBridge())
    try:
        assert str(frame.resolve()) in page._saved_frames
        page.hide_saved.setChecked(True)
        assert page.thumbs.count() == 0
        assert "已隐藏 1" in page.stats_label.text()
    finally:
        page.close()
        page.deleteLater()
        store.close()
        qapp.processEvents()


def test_saved_export_uses_current_source_and_ignores_hide_saved(qapp, tmp_path, monkeypatch) -> None:
    checklist = _add_named_frame(tmp_path, "checklist_login.png", {
        "origin": "checklist_capture", "primary": "login", "candidate_labels": ["login"],
    })
    rejected = _add_named_frame(tmp_path, "reject_battle.png", {
        "primary": "battle", "candidate_labels": ["battle"], "gate": "识别门禁拒绝",
    })
    ordinary = _add_named_frame(tmp_path, "plain_world.png")
    store = ExperienceStore(tmp_path / "experience.db")
    checklist_id = store.add_label(LabelRecord(
        frame_path=str(checklist), screen_id="login", labels="login", kind="human",
    ))
    rejected_id = store.add_label(LabelRecord(
        frame_path=str(rejected), screen_id="battle", labels="battle", kind="human",
    ))
    store.add_label(LabelRecord(
        frame_path=str(ordinary), screen_id="world", labels="world", kind="pseudo",
    ))
    store.mark_labels_consumed([rejected_id])
    before = store.label_stats()
    graph = SimpleNamespace(ids=lambda: ["login", "battle", "world"], nodes={})
    ctx = SimpleNamespace(graph=graph, store=store, unknown_frames_dir=lambda: tmp_path)
    monkeypatch.setattr(labeling_module, "ChecklistCaptureWorker", FakeChecklistCaptureWorker)
    page = LabelingPage(ctx, BusBridge())
    try:
        page.source_filter.setCurrentIndex(page.source_filter.findData("checklist"))
        page.hide_saved.setChecked(True)
        out = tmp_path / "export" / "checklist.jsonl"
        report = page._export_saved(out)
        assert report is not None
        assert report["written"] == 1
        assert report["label_ids"] == [checklist_id]
        records = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
        assert records[0]["frame_path"] == str(checklist.resolve())
        assert records[0]["kind"] == "human"
        assert report["out_sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()
        assert page.source_filter.currentData() == "checklist"
        assert page.hide_saved.isChecked()
        assert page.thumbs.count() == 0
        assert store.label_stats() == before
        assert "来源=清单采集" in page.export_hint.text()

        page.source_filter.setCurrentIndex(page.source_filter.findData("rejected"))
        rejected_out = tmp_path / "export" / "rejected.jsonl"
        rejected_report = page._export_saved(rejected_out)
        assert rejected_report is not None
        assert rejected_report["label_ids"] == [rejected_id]

        page.source_filter.setCurrentIndex(page.source_filter.findData("ordinary"))
        ordinary_out = tmp_path / "export" / "ordinary.jsonl"
        ordinary_report = page._export_saved(ordinary_out)
        assert ordinary_report is not None
        assert ordinary_report["written"] == 0
        assert ordinary_out.read_bytes() == b""
    finally:
        page.close()
        page.deleteLater()
        store.close()
        qapp.processEvents()


def test_saved_export_button_click_does_not_pass_checked_bool(labeling_page, tmp_path, monkeypatch) -> None:
    page, root, qapp = labeling_page
    export_dir = tmp_path / "exports"
    monkeypatch.setattr(
        labeling_module, "resolve",
        lambda value: export_dir if value == "data/reports" else root / value,
    )
    page.ctx.store.export_human_labels_jsonl.return_value = {
        "out": str(export_dir / "saved.jsonl"),
        "written": 0,
        "label_ids": [],
        "missing_frames": [],
        "out_sha256": "0" * 64,
        "consumed": False,
    }

    QTest.mouseClick(page.btn_export_saved, Qt.LeftButton)
    qapp.processEvents()

    args, kwargs = page.ctx.store.export_human_labels_jsonl.call_args
    assert isinstance(args[0], Path)
    assert args[0].parent == export_dir
    assert kwargs["frame_paths"] == []
    assert page.last_export_report["written"] == 0


def test_saved_export_failure_is_visible_and_retryable(labeling_page) -> None:
    page, root, _ = labeling_page
    page.ctx.store.export_human_labels_jsonl.side_effect = OSError("disk full")
    out = root / "export" / "human.jsonl"

    report = page._export_saved(out)

    assert report is None
    assert page.last_export_report is None
    assert "导出失败：OSError: disk full" in page.export_hint.text()
    assert not out.exists()


def test_human_label_save_carries_rejection_evidence_and_deduplicates(labeling_page) -> None:
    page, root, _ = labeling_page
    frame = _add_frame(root, {
        "primary": "battle",
        "confidence": 1.0,
        "candidate_labels": ["unknown", "battle"],
        "nn": {"known": False, "ood_score": 0.4862, "model_version": "onnx:uinet"},
        "gate": "识别门禁拒绝：nn_known=False",
    })
    page.refresh()
    _select_first(page)

    page._save()

    record = page.ctx.store.add_label.call_args.args[0]
    assert record.frame_path == str(frame)
    assert record.screen_id == "battle"
    assert record.labels == "battle"
    assert record.kind == "human"
    assert record.meta["rejection"]["nn"]["ood_score"] == 0.4862
    assert str(frame) in page._saved_frames
    assert "已保存" in page.save_hint.text()
    assert page._current == frame
    assert page.big._img is not None
    assert not page.btn_save.isEnabled()
    assert page.btn_save.text() == "已保存"

    page.hide_saved.setChecked(True)
    assert page.thumbs.count() == 0
    assert "已隐藏 1" in page.stats_label.text()
    page.hide_saved.setChecked(False)
    assert page.thumbs.count() == 1

    page.refresh()
    _select_first(page)
    assert not page.btn_save.isEnabled()
    page._save()
    assert page.ctx.store.add_label.call_count == 1


def test_human_label_save_failure_is_visible_and_retryable(labeling_page) -> None:
    page, root, _ = labeling_page
    _add_frame(root)
    page.refresh()
    _select_first(page)
    page.ctx.store.add_label.side_effect = RuntimeError("database unavailable")

    page._save()

    assert "database unavailable" in page.save_hint.text()
    assert not page._saved_frames
    assert page.btn_save.isEnabled()


def test_labeling_displays_chinese_name_but_saves_screen_id(labeling_page) -> None:
    page, root, _ = labeling_page
    page.ctx.graph.nodes["battle"] = SimpleNamespace(cn_name="战斗", overlay=False)
    _add_frame(root, {
        "primary": "battle",
        "confidence": 1.0,
        "candidate_labels": ["battle"],
        "nn": {"known": False, "ood_score": 0.4862, "model_version": "onnx:uinet"},
        "gate": "识别检查未通过",
    })
    page.refresh()

    _select_first(page)

    assert page.screen_combo.currentText() == "战斗"
    assert page.screen_combo.currentData() == "battle"
    assert "界面=战斗" in page.evidence_label.text()

    page._save()

    record = page.ctx.store.add_label.call_args.args[0]
    assert record.screen_id == "battle"
    assert record.labels == "battle"


def test_preflight_report_viewer_reads_latest_report(labeling_page, tmp_path, monkeypatch) -> None:
    page, _, app = labeling_page
    reports = tmp_path / "reports"
    old_dir = reports / "iteration100"
    new_dir = reports / "iteration101"
    old_dir.mkdir(parents=True)
    new_dir.mkdir(parents=True)
    old_path = old_dir / "real_preflight_report.json"
    new_path = new_dir / "real_preflight_report.json"
    old_path.write_text(json.dumps(_preflight_audit_report(window_found=False)), encoding="utf-8")
    new_path.write_text(json.dumps(_preflight_audit_report()), encoding="utf-8")
    os.utime(old_path, ns=(1_000_000_000, 1_000_000_000))
    os.utime(new_path, ns=(2_000_000_000, 2_000_000_000))
    original_resolve = labeling_module.resolve
    monkeypatch.setattr(
        labeling_module, "resolve",
        lambda value: reports if value == "data/reports" else original_resolve(value),
    )

    QTest.mouseClick(page.btn_read_preflight_report, Qt.LeftButton)
    app.processEvents()

    assert page.last_preflight_audit_path == new_path
    assert page.last_preflight_audit_report == _preflight_audit_report()
    hint = page.checklist_preflight_report_hint.text()
    assert "窗口=已找到｜抓帧=成功" in hint
    assert "窗口尝试=2｜抓帧尝试=1" in hint
    assert "输入控制器=未创建｜键鼠输入=未发送" in hint
    assert hashlib.sha256(new_path.read_bytes()).hexdigest() in hint
    assert page.preflight_report_history.count() == 2
    assert Path(page.preflight_report_history.item(0).data(Qt.UserRole)) == new_path

    page._on_preflight_history_selected(page.preflight_report_history.item(1))
    assert page.last_preflight_audit_path == old_path
    assert page.last_preflight_audit_report["window_found"] is False
    assert "窗口=未找到｜抓帧=成功" in page.checklist_preflight_report_hint.text()


def test_preflight_report_viewer_reports_malformed_json(labeling_page, tmp_path, monkeypatch) -> None:
    page, _, app = labeling_page
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "real_preflight_report.json").write_text("{broken", encoding="utf-8")
    original_resolve = labeling_module.resolve
    monkeypatch.setattr(
        labeling_module, "resolve",
        lambda value: reports if value == "data/reports" else original_resolve(value),
    )

    QTest.mouseClick(page.btn_read_preflight_report, Qt.LeftButton)
    app.processEvents()

    assert page.last_preflight_audit_report is None
    assert page.last_preflight_audit_path is None
    assert page.preflight_report_history.count() == 1
    assert "读取失败" in page.checklist_preflight_report_hint.text()
    assert "JSONDecodeError" in page.checklist_preflight_report_hint.text()


def test_preflight_report_viewer_reports_missing_directory(labeling_page, tmp_path, monkeypatch) -> None:
    page, _, app = labeling_page
    reports = tmp_path / "missing_reports"
    original_resolve = labeling_module.resolve
    monkeypatch.setattr(
        labeling_module, "resolve",
        lambda value: reports if value == "data/reports" else original_resolve(value),
    )

    QTest.mouseClick(page.btn_read_preflight_report, Qt.LeftButton)
    app.processEvents()

    assert page.last_preflight_audit_report is None
    assert "未找到只读预检报告" in page.checklist_preflight_report_hint.text()


def test_preflight_report_viewer_rejects_input_evidence(labeling_page, tmp_path, monkeypatch) -> None:
    page, _, app = labeling_page
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "real_preflight_report.json").write_text(
        json.dumps(_preflight_audit_report(input_controller_created=True)), encoding="utf-8",
    )
    original_resolve = labeling_module.resolve
    monkeypatch.setattr(
        labeling_module, "resolve",
        lambda value: reports if value == "data/reports" else original_resolve(value),
    )

    QTest.mouseClick(page.btn_read_preflight_report, Qt.LeftButton)
    app.processEvents()

    assert page.last_preflight_audit_report is None
    assert "包含输入操作" in page.checklist_preflight_report_hint.text()


def test_checklist_card_loads_default_screens_and_starts(labeling_page) -> None:
    page, root, app = labeling_page
    page.checklist_out_dir = root / "checklist"

    assert len(page._checklist_screens) == 8
    assert "未开始｜共 8 项" in page.checklist_status.text()
    assert page.checklist_preview.text() == "尚未采集画面"
    assert not page.btn_checklist_start.isEnabled()
    assert not page.btn_checklist_capture.isEnabled()
    assert not page.btn_checklist_enqueue.isEnabled()

    _complete_preflight(page, app)

    assert page._preflight_ok is True
    assert page.btn_checklist_start.isEnabled()
    assert page.checklist_preview.pixmap() is not None
    assert not page.checklist_preview.pixmap().isNull()
    assert "检查通过" in page.checklist_preflight_label.text()
    page._start_checklist()

    assert page._checklist_active is True
    assert page._checklist_index == 0
    assert "登录界面" in page.checklist_status.text()
    assert page.btn_checklist_capture.isEnabled()
    assert page.btn_checklist_skip.isEnabled()
    assert page.btn_checklist_stop.isEnabled()
    assert not page.btn_checklist_start.isEnabled()


def test_checklist_capture_advances_and_marks_duplicate(checked_labeling_page) -> None:
    page, root, _ = checked_labeling_page
    page.checklist_out_dir = root / "checklist"
    image = capture_real_frame.read_image(_add_frame(root))
    capture_real_frame.save_capture(image, page.checklist_out_dir, "login", source_kind="fixture")
    duplicate = capture_real_frame.save_capture(
        image, page.checklist_out_dir, "login", source_kind="fixture",
    )
    preview = Path(duplicate["path"])
    page._start_checklist()
    page._capture_checklist_current()
    worker = page.checklist_worker
    assert isinstance(worker, FakeChecklistCaptureWorker)
    assert worker.label == "login"
    assert worker.isRunning()
    assert not page.btn_checklist_capture.isEnabled()
    assert not page.btn_checklist_stop.isEnabled()

    worker.finish(duplicate)

    assert page._checklist_index == 0
    assert page._checklist_results[0]["status"] == "duplicate"
    assert page._checklist_results[0]["confirmed"] is False
    assert "请确认画面" in page.checklist_status.text()
    assert page.checklist_progress.value() == 0
    assert not page.btn_checklist_capture.isEnabled()
    assert not page.btn_checklist_skip.isEnabled()
    assert page.btn_checklist_confirm.isEnabled()
    assert page.btn_checklist_retake.isEnabled()
    assert not page.btn_checklist_preflight.isEnabled()
    assert page.checklist_preview.pixmap() is not None
    assert not page.checklist_preview.pixmap().isNull()
    assert preview.name in page.checklist_preview_path.text()
    assert duplicate["sha256"][:12] in page.checklist_preview_path.text()

    QTest.mouseClick(page.btn_checklist_confirm, Qt.LeftButton)
    assert page._checklist_index == 1
    assert page._checklist_results[0]["confirmed"] is True
    assert "主菜单" in page.checklist_status.text()
    assert page.btn_checklist_capture.isEnabled()


def test_checklist_retake_moves_previous_capture_to_discarded(checked_labeling_page) -> None:
    page, root, _ = checked_labeling_page
    page.checklist_out_dir = root / "checklist"
    source_frame = _add_frame(root)
    capture = capture_real_frame.save_capture(
        capture_real_frame.read_image(source_frame), page.checklist_out_dir, "login",
        source_kind="fixture",
    )
    page._start_checklist()
    page._capture_checklist_current()
    page.checklist_worker.finish(capture)
    assert page.btn_checklist_retake.isEnabled()

    page._retake_checklist_previous()

    assert page._checklist_index == 0
    assert page._checklist_results == []
    assert not Path(capture["path"]).exists()
    assert Path(page._checklist_discarded[0]["discarded_path"]).is_file()
    assert capture_real_frame.load_manifest(root / "checklist" / "manifest.json")["frames"] == []
    assert page.checklist_preview.text() == "尚未采集画面"
    assert "登录界面" in page.checklist_status.text()
    assert page.btn_checklist_capture.isEnabled()


def test_checklist_retake_duplicate_keeps_original_capture(checked_labeling_page) -> None:
    page, root, _ = checked_labeling_page
    original = _add_frame(root)
    page.checklist_out_dir = root / "checklist"
    page._start_checklist()
    page._capture_checklist_current()
    page.checklist_worker.finish({
        "duplicate": True, "path": str(original), "sha256": "abc", "source_kind": "fixture",
    })

    page._retake_checklist_previous()

    assert page._checklist_index == 0
    assert page._checklist_results == []
    assert original.is_file()
    assert page._checklist_discarded[0]["action"] == "duplicate_result_removed"
    assert page._checklist_discarded[0]["sha256"] == "abc"


@pytest.mark.parametrize("mutation", ["tampered", "missing"])
def test_checklist_confirm_revalidates_pending_file(checked_labeling_page, mutation) -> None:
    page, root, _ = checked_labeling_page
    page.checklist_out_dir = root / "checklist"
    capture = capture_real_frame.save_capture(
        capture_real_frame.read_image(_add_frame(root)), page.checklist_out_dir, "login",
        source_kind="fixture",
    )
    page._start_checklist()
    page._capture_checklist_current()
    page.checklist_worker.finish(capture)
    source = Path(capture["path"])
    if mutation == "tampered":
        source.write_bytes(b"tampered")
    else:
        source.unlink()

    page._confirm_checklist_current()

    assert page._checklist_index == 0
    assert page._checklist_results[0]["confirmed"] is False
    expected = "SHA-256" if mutation == "tampered" else "FileNotFoundError"
    assert expected in page._checklist_results[0]["integrity_error"]
    assert "完整性校验失败" in page.checklist_status.text()
    assert not page.btn_checklist_confirm.isEnabled()
    assert page.btn_checklist_retake.isEnabled()

    page._retake_checklist_previous()

    assert page._checklist_results == []
    discarded = page._checklist_discarded[0]
    assert discarded["action"] == "integrity_failed_discarded"
    assert capture_real_frame.load_manifest(root / "checklist" / "manifest.json")["frames"] == []
    if mutation == "tampered":
        assert discarded["hash_mismatch"] is True
        assert Path(discarded["discarded_path"]).is_file()
    else:
        assert discarded["missing"] is True
        assert discarded["discarded_path"] == ""
    assert page.btn_checklist_capture.isEnabled()


def test_checklist_retake_failure_keeps_previous_result(checked_labeling_page, monkeypatch) -> None:
    page, root, _ = checked_labeling_page
    page.checklist_out_dir = root / "checklist"
    source_frame = _add_frame(root)
    capture = capture_real_frame.save_capture(
        capture_real_frame.read_image(source_frame), page.checklist_out_dir, "login",
        source_kind="fixture",
    )
    page._start_checklist()
    page._capture_checklist_current()
    page.checklist_worker.finish(capture)
    monkeypatch.setattr(
        capture_real_frame, "discard_capture",
        Mock(side_effect=OSError("discard failed")),
    )

    page._retake_checklist_previous()

    assert page._checklist_index == 0
    assert len(page._checklist_results) == 1
    assert page._checklist_results[0]["confirmed"] is False
    assert Path(capture["path"]).is_file()
    assert "重采准备失败" in page.checklist_status.text()


def test_checklist_results_enqueue_as_rejected_with_sidecar(checked_labeling_page) -> None:
    page, root, _ = checked_labeling_page
    page.checklist_out_dir = root / "checklist"
    source = Path(
        "D:/xiix/data/reports/iteration24_real_perception_offline/"
        "1795490526241396900/before.png"
    )
    capture = capture_real_frame.save_capture(
        capture_real_frame.read_image(source), page.checklist_out_dir, "login",
        source_kind="fixture",
    )
    page._start_checklist()
    page._capture_checklist_current()
    page.checklist_worker.finish(capture)
    page._confirm_checklist_current()
    page._stop_checklist()
    assert page.btn_checklist_enqueue.isEnabled()

    page._enqueue_checklist_results()

    target = root / f"checklist_{capture['sha256'][:16]}.png"
    assert target.is_file()
    sidecar = json.loads(target.with_suffix(".json").read_text(encoding="utf-8"))
    assert sidecar["origin"] == "checklist_capture"
    assert sidecar["primary"] == "login"
    assert sidecar["candidate_labels"] == ["login"]
    assert sidecar["source_sha256"] == capture["sha256"]
    record = page.ctx.store.add_label.call_args.args[0]
    assert record.frame_path == str(target)
    assert record.screen_id == "login"
    assert record.kind == "rejected"
    assert record.teacher == "checklist_capture"
    assert record.meta["origin"] == "checklist_capture"
    assert page.thumbs.count() == 1
    assert not page.btn_checklist_enqueue.isEnabled()
    assert "已加入 1 张" in page.checklist_enqueue_hint.text()

    page._enqueue_checklist_results()
    assert page.ctx.store.add_label.call_count == 1


def test_checklist_enqueue_uses_validated_bytes(checked_labeling_page, monkeypatch) -> None:
    page, root, _ = checked_labeling_page
    page.checklist_out_dir = root / "checklist"
    capture = capture_real_frame.save_capture(
        capture_real_frame.read_image(_add_frame(root)), page.checklist_out_dir, "login",
        source_kind="fixture",
    )
    page._start_checklist()
    page._capture_checklist_current()
    page.checklist_worker.finish(capture)
    page._confirm_checklist_current()
    page._stop_checklist()
    original_read = capture_real_frame.read_verified_capture

    def read_then_tamper(*args, **kwargs):
        source, data = original_read(*args, **kwargs)
        source.write_bytes(data + b"post-validation-tamper")
        return source, data

    monkeypatch.setattr(capture_real_frame, "read_verified_capture", read_then_tamper)

    page._enqueue_checklist_results()

    target = root / f"checklist_{capture['sha256'][:16]}.png"
    assert hashlib.sha256(target.read_bytes()).hexdigest() == capture["sha256"]
    assert Path(capture["path"]).read_bytes().endswith(b"post-validation-tamper")
    assert "已加入 1 张" in page.checklist_enqueue_hint.text()


@pytest.mark.parametrize("mutation", ["tampered", "missing"])
def test_checklist_enqueue_rejects_invalid_source_before_copy(checked_labeling_page, mutation) -> None:
    page, root, _ = checked_labeling_page
    page.checklist_out_dir = root / "checklist"
    page._start_checklist()
    image = capture_real_frame.read_image(_add_frame(root))
    for label, frame in (("login", image), ("main_menu", np.full_like(image, 64))):
        capture = capture_real_frame.save_capture(
            frame, page.checklist_out_dir, label, source_kind="fixture",
        )
        page._capture_checklist_current()
        page.checklist_worker.finish(capture)
        page._confirm_checklist_current()
    page._stop_checklist()
    source = Path(page._checklist_results[1]["path"])
    if mutation == "tampered":
        source.write_bytes(b"tampered")
    else:
        source.unlink()

    page._enqueue_checklist_results()

    assert not list(page.ctx.unknown_frames_dir().glob("checklist_*.png"))
    page.ctx.store.add_label.assert_not_called()
    assert page._checklist_queued == set()
    assert "入队前完整性校验失败" in page.checklist_enqueue_hint.text()
    assert "未加入任何画面" in page.checklist_enqueue_hint.text()
    assert page.btn_checklist_enqueue.isEnabled()


def test_checklist_enqueue_failure_is_visible_and_retryable(checked_labeling_page) -> None:
    page, root, _ = checked_labeling_page
    page.checklist_out_dir = root / "checklist"
    source = Path(
        "D:/xiix/data/reports/iteration24_real_perception_offline/"
        "1795490526241396900/before.png"
    )
    capture = capture_real_frame.save_capture(
        capture_real_frame.read_image(source), page.checklist_out_dir, "login",
        source_kind="fixture",
    )
    page._start_checklist()
    page._capture_checklist_current()
    page.checklist_worker.finish(capture)
    page._confirm_checklist_current()
    page._stop_checklist()
    page.ctx.store.add_label.side_effect = RuntimeError("database unavailable")

    page._enqueue_checklist_results()

    assert "database unavailable" in page.checklist_enqueue_hint.text()
    assert "当前项已回滚" in page.checklist_enqueue_hint.text()
    assert page.btn_checklist_enqueue.isEnabled()
    assert capture["sha256"] not in page._checklist_queued
    target = root / f"checklist_{capture['sha256'][:16]}.png"
    assert not target.exists()
    assert not target.with_suffix(".json").exists()

    page.ctx.store.add_label.side_effect = None
    page._enqueue_checklist_results()
    assert page.ctx.store.add_label.call_count == 2
    assert capture["sha256"] in page._checklist_queued
    assert "已加入 1 张" in page.checklist_enqueue_hint.text()


def test_checklist_enqueue_rolls_back_when_sidecar_write_fails(
    checked_labeling_page, monkeypatch,
) -> None:
    page, root, _ = checked_labeling_page
    page.checklist_out_dir = root / "checklist"
    capture = capture_real_frame.save_capture(
        capture_real_frame.read_image(_add_frame(root)), page.checklist_out_dir, "login",
        source_kind="fixture",
    )
    page._start_checklist()
    page._capture_checklist_current()
    page.checklist_worker.finish(capture)
    page._confirm_checklist_current()
    page._stop_checklist()
    original_write = capture_real_frame.atomic_write_bytes

    def fail_sidecar(path, data):
        if Path(path).suffix == ".json":
            raise OSError("sidecar write failed")
        return original_write(path, data)

    monkeypatch.setattr(capture_real_frame, "atomic_write_bytes", fail_sidecar)

    page._enqueue_checklist_results()

    target = root / f"checklist_{capture['sha256'][:16]}.png"
    assert not target.exists()
    assert not target.with_suffix(".json").exists()
    assert not target.with_name(target.name + ".tmp").exists()
    page.ctx.store.add_label.assert_not_called()
    assert capture["sha256"] not in page._checklist_queued
    assert "sidecar write failed" in page.checklist_enqueue_hint.text()
    assert "当前项已回滚" in page.checklist_enqueue_hint.text()


def test_checklist_enqueue_restores_existing_files_on_failure(checked_labeling_page) -> None:
    page, root, _ = checked_labeling_page
    page.checklist_out_dir = root / "checklist"
    capture = capture_real_frame.save_capture(
        capture_real_frame.read_image(_add_frame(root)), page.checklist_out_dir, "login",
        source_kind="fixture",
    )
    page._start_checklist()
    page._capture_checklist_current()
    page.checklist_worker.finish(capture)
    page._confirm_checklist_current()
    page._stop_checklist()
    target = root / f"checklist_{capture['sha256'][:16]}.png"
    sidecar = target.with_suffix(".json")
    target.write_bytes(b"old-target")
    sidecar.write_bytes(b'{"old":true}\n')
    page.ctx.store.add_label.side_effect = RuntimeError("database unavailable")

    page._enqueue_checklist_results()

    assert target.read_bytes() == b"old-target"
    assert sidecar.read_bytes() == b'{"old":true}\n'
    assert not target.with_name(target.name + ".tmp").exists()
    assert not sidecar.with_name(sidecar.name + ".tmp").exists()
    assert capture["sha256"] not in page._checklist_queued
    assert "当前项已回滚" in page.checklist_enqueue_hint.text()


def test_checklist_preview_reports_missing_image(labeling_page) -> None:
    page, root, _ = labeling_page
    page._set_checklist_preview(root / "missing.png", "abc")
    assert page.checklist_preview.text() == "画面读取失败"
    assert "无法读取" in page.checklist_preview_path.text()


def test_checklist_failure_invalidates_preflight_and_requires_recheck(checked_labeling_page) -> None:
    page, root, app = checked_labeling_page
    page.checklist_out_dir = root / "checklist"
    page._start_checklist()
    page._capture_checklist_current()
    page.checklist_worker.fail("GameWindowNotFoundError: 未找到游戏窗口")

    assert page._checklist_index == 0
    assert page._checklist_results[0]["status"] == "error"
    assert "采集失败" in page.checklist_status.text()
    assert page._preflight_ok is False
    assert not page.btn_checklist_capture.isEnabled()
    assert page.btn_checklist_skip.isEnabled()
    assert page.btn_checklist_preflight.isEnabled()

    page._capture_checklist_current()
    assert page.checklist_worker is None
    _complete_preflight(page, app)
    page._capture_checklist_current()
    assert page.checklist_worker is not None
    assert page.checklist_worker.isRunning()


def test_checklist_skip_and_stop_write_partial_report(checked_labeling_page) -> None:
    page, root, _ = checked_labeling_page
    page.checklist_out_dir = root / "checklist"
    page._start_checklist()
    page._skip_checklist_current()

    assert page._checklist_index == 1
    assert page._checklist_results[0]["status"] == "skipped"
    page._stop_checklist()

    report_path = root / "checklist" / "checklist_report.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["total"] == 8
    assert report["captured"] == 0
    assert report["skipped"] == 1
    assert report["errors"] == 0
    assert report["confirmed"] == 0
    assert report["unconfirmed"] == 0
    assert report["input_controller_created"] is False
    assert report["keyboard_mouse_input_sent"] is False
    assert report["preflight_checked"] is True
    assert report["preflight"]["sha256"] == _preflight_report()["sha256"]
    assert "清单采集已停止" in page.checklist_status.text()
    assert page._preflight_ok is False
    assert not page.btn_checklist_start.isEnabled()
    assert not page.btn_checklist_capture.isEnabled()
    assert page.coverage_worker is None
    assert "尚未采集" in page.checklist_coverage_label.text()


def test_checklist_finish_automatically_refreshes_coverage(checked_labeling_page) -> None:
    page, root, app = checked_labeling_page
    page.checklist_out_dir = root / "checklist"
    capture = capture_real_frame.save_capture(
        capture_real_frame.read_image(_add_frame(root)), page.checklist_out_dir, "login",
        source_kind="fixture",
    )
    page._start_checklist()
    page._capture_checklist_current()
    page.checklist_worker.finish(capture)
    page._confirm_checklist_current()
    page._stop_checklist()

    worker = page.coverage_worker
    assert isinstance(worker, FakeCoverageAuditWorker)
    assert worker.isRunning()
    assert Path(worker.report_path) == root / "checklist" / "checklist_report.json"
    assert not page.btn_checklist_coverage.isEnabled()
    worker.finish(_coverage_report())
    app.processEvents()
    assert page.coverage_report["targets_total"] == 6
    assert "真实覆盖 0/6" in page.checklist_coverage_label.text()
    assert "报告=" in page.checklist_status.text()


def test_checklist_finish_does_not_refresh_when_report_save_fails(checked_labeling_page, monkeypatch) -> None:
    page, root, _ = checked_labeling_page
    page.checklist_out_dir = root / "checklist"
    page._start_checklist()
    page._skip_checklist_current()
    monkeypatch.setattr(
        capture_real_checklist, "write_report",
        Mock(side_effect=OSError("disk full")),
    )

    page._stop_checklist()

    assert "报告保存失败" in page.checklist_status.text()
    assert page.coverage_worker is None
    assert page.coverage_report is None


def test_unconfirmed_capture_is_reported_but_not_enqueued(checked_labeling_page) -> None:
    page, root, _ = checked_labeling_page
    page.checklist_out_dir = root / "checklist"
    capture = capture_real_frame.save_capture(
        capture_real_frame.read_image(_add_frame(root)), page.checklist_out_dir, "login",
        source_kind="fixture",
    )
    page._start_checklist()
    page._capture_checklist_current()
    page.checklist_worker.finish(capture)

    assert page._checklist_index == 0
    assert page._checklist_results[0]["confirmed"] is False
    page._stop_checklist()

    report = json.loads((root / "checklist" / "checklist_report.json").read_text(encoding="utf-8"))
    assert report["captured"] == 1
    assert report["confirmed"] == 0
    assert report["unconfirmed"] == 1
    assert report["results"][0]["confirmed"] is False
    assert not page.btn_checklist_enqueue.isEnabled()


def test_coverage_summary_without_manifest_shows_zero_state(labeling_page) -> None:
    page, root, _ = labeling_page
    page.checklist_out_dir = root / "missing_corpus"

    QTest.mouseClick(page.btn_checklist_coverage, Qt.LeftButton)

    assert page.coverage_worker is None
    assert page.coverage_report is None
    assert "尚未采集" in page.checklist_coverage_label.text()
    assert "缺口 6" in page.checklist_coverage_label.text()


def test_coverage_summary_renders_six_targets(labeling_page) -> None:
    page, root, app = labeling_page
    page.checklist_out_dir = root / "corpus"
    capture_real_frame.save_capture(
        capture_real_frame.read_image(_add_frame(root)), page.checklist_out_dir, "login",
        source_kind="fixture",
    )

    QTest.mouseClick(page.btn_checklist_coverage, Qt.LeftButton)
    worker = page.coverage_worker
    assert isinstance(worker, FakeCoverageAuditWorker)
    assert worker.isRunning()
    assert not page.btn_checklist_coverage.isEnabled()
    worker.finish(_coverage_report())
    app.processEvents()

    text = page.checklist_coverage_label.text()
    assert page.coverage_report["targets_total"] == 6
    assert page.btn_checklist_coverage.isEnabled()
    assert "真实覆盖 0/6" in text
    assert "夹具 2" in text
    assert "已确认 2" in text
    for label in ("login", "main_menu", "world", "map", "daily_training", "mail"):
        assert f"画面 {label}" in text
    assert "画面 login：真实 0｜夹具 1｜已确认 1｜缺口 1" in text


def test_coverage_summary_failure_is_visible_and_retryable(labeling_page) -> None:
    page, root, app = labeling_page
    page.checklist_out_dir = root / "corpus"
    capture_real_frame.save_capture(
        capture_real_frame.read_image(_add_frame(root)), page.checklist_out_dir, "login",
        source_kind="fixture",
    )

    QTest.mouseClick(page.btn_checklist_coverage, Qt.LeftButton)
    page.coverage_worker.fail("FileNotFoundError: manifest missing")
    app.processEvents()

    assert page.coverage_report is None
    assert page.btn_checklist_coverage.isEnabled()
    assert "覆盖审计失败" in page.checklist_coverage_label.text()
    assert "manifest missing" in page.checklist_coverage_label.text()


def test_coverage_summary_export_requires_successful_audit(labeling_page) -> None:
    page, root, _ = labeling_page
    out = root / "coverage.json"

    report = page._export_coverage_summary(out)

    assert report is None
    assert page.last_coverage_export_report is None
    assert not out.exists()
    assert "请先刷新覆盖摘要" in page.checklist_coverage_export_hint.text()


def test_coverage_summary_export_writes_exact_json_and_hash(labeling_page) -> None:
    page, root, app = labeling_page
    page.checklist_out_dir = root / "corpus"
    capture_real_frame.save_capture(
        capture_real_frame.read_image(_add_frame(root)), page.checklist_out_dir, "login",
        source_kind="fixture",
    )
    QTest.mouseClick(page.btn_checklist_coverage, Qt.LeftButton)
    page.coverage_worker.finish(_coverage_report())
    app.processEvents()
    assert page.btn_checklist_export_coverage.isEnabled()
    out = root / "export" / "coverage.json"

    report = page._export_coverage_summary(out)

    assert report is not None
    assert json.loads(out.read_text(encoding="utf-8")) == page.coverage_report
    assert report["bytes"] == out.stat().st_size
    assert report["sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()
    assert report["targets_total"] == 6
    assert report["targets_covered"] == 0
    assert page.last_coverage_export_report == report
    assert "已导出 0/6 个目标" in page.checklist_coverage_export_hint.text()


def test_coverage_summary_export_failure_is_visible_and_retryable(labeling_page, monkeypatch) -> None:
    page, root, app = labeling_page
    page.checklist_out_dir = root / "corpus"
    capture_real_frame.save_capture(
        capture_real_frame.read_image(_add_frame(root)), page.checklist_out_dir, "login",
        source_kind="fixture",
    )
    QTest.mouseClick(page.btn_checklist_coverage, Qt.LeftButton)
    page.coverage_worker.finish(_coverage_report())
    app.processEvents()
    out = root / "export" / "coverage.json"
    original_write = capture_real_checklist.write_report
    monkeypatch.setattr(
        capture_real_checklist, "write_report",
        Mock(side_effect=OSError("disk full")),
    )

    assert page._export_coverage_summary(out) is None
    assert page.last_coverage_export_report is None
    assert not out.exists()
    assert "导出失败：OSError: disk full" in page.checklist_coverage_export_hint.text()

    monkeypatch.setattr(capture_real_checklist, "write_report", original_write)
    assert page._export_coverage_summary(out) is not None
    assert out.is_file()


def test_coverage_summary_export_defaults_to_capture_directory(labeling_page) -> None:
    page, root, app = labeling_page
    page.checklist_out_dir = root / "corpus"
    capture_real_frame.save_capture(
        capture_real_frame.read_image(_add_frame(root)), page.checklist_out_dir, "login",
        source_kind="fixture",
    )
    QTest.mouseClick(page.btn_checklist_coverage, Qt.LeftButton)
    page.coverage_worker.finish(_coverage_report())
    app.processEvents()

    report = page._export_coverage_summary()

    assert report is not None
    assert Path(report["out"]).parent == root / "corpus"
    assert Path(report["out"]).name.startswith("coverage_summary_")
    assert Path(report["out"]).is_file()


def test_coverage_export_evidence_is_cleared_on_refresh(labeling_page) -> None:
    page, root, app = labeling_page
    page.checklist_out_dir = root / "corpus"
    capture_real_frame.save_capture(
        capture_real_frame.read_image(_add_frame(root)), page.checklist_out_dir, "login",
        source_kind="fixture",
    )
    QTest.mouseClick(page.btn_checklist_coverage, Qt.LeftButton)
    page.coverage_worker.finish(_coverage_report())
    app.processEvents()
    assert page._export_coverage_summary(root / "first.json") is not None
    assert page.last_coverage_export_report is not None

    QTest.mouseClick(page.btn_checklist_coverage, Qt.LeftButton)

    assert page.coverage_report is None
    assert page.last_coverage_export_report is None
    assert not page.btn_checklist_export_coverage.isEnabled()
    page.coverage_worker.finish(_coverage_report())
    app.processEvents()
    assert page.last_coverage_export_report is None


def test_coverage_export_is_blocked_during_active_checklist(checked_labeling_page) -> None:
    page, root, app = checked_labeling_page
    page.checklist_out_dir = root / "corpus"
    capture_real_frame.save_capture(
        capture_real_frame.read_image(_add_frame(root)), page.checklist_out_dir, "login",
        source_kind="fixture",
    )
    QTest.mouseClick(page.btn_checklist_coverage, Qt.LeftButton)
    page.coverage_worker.finish(_coverage_report())
    app.processEvents()
    page._start_checklist()

    assert page.coverage_report is None
    assert page.last_coverage_export_report is None
    report = page._export_coverage_summary(root / "blocked.json")

    assert report is None
    assert not (root / "blocked.json").exists()
    assert "请等待采集和覆盖审计完成" in page.checklist_coverage_export_hint.text()


def test_checklist_start_is_blocked_while_coverage_audit_runs(checked_labeling_page) -> None:
    page, root, _ = checked_labeling_page
    page.checklist_out_dir = root / "corpus"
    capture_real_frame.save_capture(
        capture_real_frame.read_image(_add_frame(root)), page.checklist_out_dir, "login",
        source_kind="fixture",
    )
    page._run_coverage_audit()
    assert page.coverage_worker.isRunning()

    page._start_checklist()

    assert not page._checklist_active
    assert "审计进行中" in page.checklist_coverage_label.text()


def test_coverage_export_history_lists_and_reads_reports(labeling_page) -> None:
    page, root, app = labeling_page
    page.checklist_out_dir = root / "corpus"
    capture_real_frame.save_capture(
        capture_real_frame.read_image(_add_frame(root)), page.checklist_out_dir, "login",
        source_kind="fixture",
    )
    page._run_coverage_audit()
    page.coverage_worker.finish(_coverage_report())
    app.processEvents()
    page._export_coverage_summary()
    latest = page._export_coverage_summary()

    assert page.checklist_coverage_history.count() == 2
    item = page.checklist_coverage_history.item(0)
    assert Path(item.data(Qt.UserRole)) == Path(latest["out"])
    page._on_coverage_history_selected(item)

    assert page.coverage_history_report == page.coverage_report
    assert "真实覆盖 0/6" in page.checklist_coverage_history_hint.text()
    assert latest["sha256"] in page.checklist_coverage_history_hint.text()
    assert page.last_coverage_export_report == latest


def test_coverage_export_history_reports_malformed_json(labeling_page) -> None:
    page, root, _ = labeling_page
    page.checklist_out_dir = root / "corpus"
    page.checklist_out_dir.mkdir(parents=True, exist_ok=True)
    (page.checklist_out_dir / "coverage_summary_bad.json").write_text("{broken", encoding="utf-8")
    (page.checklist_out_dir / "coverage_summary_bad_targets.json").write_text(
        json.dumps({"schema_version": 1, "targets": ["not-an-object"]}), encoding="utf-8",
    )

    page._refresh_coverage_history()
    assert page.checklist_coverage_history.count() == 2
    for index in range(2):
        item = page.checklist_coverage_history.item(index)
        assert "读取失败" in item.text()
        page._on_coverage_history_selected(item)
        assert page.coverage_history_report is None
        assert "读取失败" in page.checklist_coverage_history_hint.text()


def test_checklist_session_restores_progress_and_requires_preflight(qapp, tmp_path, monkeypatch) -> None:
    corpus = tmp_path / "corpus"
    graph = SimpleNamespace(ids=lambda: ["login", "main_menu", "world"], nodes={})
    store = Mock()
    store.label_stats.return_value = {"total": 0, "pending": 0, "per_kind": {}}
    ctx = SimpleNamespace(
        graph=graph, store=store, cfg=Config(), unknown_frames_dir=lambda: tmp_path,
    )
    monkeypatch.setattr(labeling_module, "ChecklistCaptureWorker", FakeChecklistCaptureWorker)
    monkeypatch.setattr(labeling_module, "RealModePreflightWorker", FakeRealModePreflightWorker)
    original_resolve = labeling_module.resolve
    monkeypatch.setattr(
        labeling_module, "resolve",
        lambda value: corpus if value == "data/real_frames/checklist" else original_resolve(value),
    )
    page = LabelingPage(ctx, BusBridge())
    _complete_preflight(page, qapp)
    page._start_checklist()
    page._capture_checklist_current()
    image = capture_real_frame.read_image(_add_frame(tmp_path))
    login_capture = capture_real_frame.save_capture(
        image, corpus, "login", source_kind="fixture",
    )
    page.checklist_worker.finish(login_capture)
    page._confirm_checklist_current()
    page._skip_checklist_current()
    page._capture_checklist_current()
    world_capture = capture_real_frame.save_capture(
        np.full_like(image, 64), corpus, "world", source_kind="fixture",
    )
    page.checklist_worker.finish(world_capture)
    session_path = corpus / labeling_module.CHECKLIST_SESSION_NAME
    assert session_path.is_file()
    page.close()
    page.deleteLater()
    qapp.processEvents()

    restored = LabelingPage(ctx, BusBridge())
    try:
        assert restored._checklist_active is True
        assert restored._checklist_index == 2
        assert [item["status"] for item in restored._checklist_results] == [
            "captured", "skipped", "captured",
        ]
        assert restored._checklist_results[0]["confirmed"] is True
        assert restored._checklist_results[-1]["confirmed"] is False
        assert restored._preflight_ok is False
        assert restored.preflight_report is None
        assert not restored.btn_checklist_capture.isEnabled()
        assert not restored.btn_checklist_confirm.isEnabled()
        assert restored.btn_checklist_preflight.isEnabled()
        assert "已恢复进度" in restored.checklist_session_hint.text()

        pending_name = Path(restored._checklist_results[-1]["path"]).name
        restored._on_checklist_preflight_failed("fixture: 重新检查失败")
        assert pending_name in restored.checklist_preview_path.text()
        assert not restored.btn_checklist_confirm.isEnabled()
        _complete_preflight(restored, qapp)
        assert pending_name in restored.checklist_preview_path.text()
        assert restored.btn_checklist_confirm.isEnabled()
        restored._confirm_checklist_current()
        assert restored._checklist_index == 3
        assert json.loads(session_path.read_text(encoding="utf-8"))["index"] == 3
    finally:
        restored.close()
        restored.deleteLater()
        qapp.processEvents()


def test_checklist_session_restores_discarded_records(qapp, tmp_path, monkeypatch) -> None:
    corpus = tmp_path / "corpus"
    graph = SimpleNamespace(ids=lambda: ["login"], nodes={})
    store = Mock()
    store.label_stats.return_value = {"total": 0, "pending": 0, "per_kind": {}}
    ctx = SimpleNamespace(
        graph=graph, store=store, cfg=Config(), unknown_frames_dir=lambda: tmp_path,
    )
    monkeypatch.setattr(labeling_module, "ChecklistCaptureWorker", FakeChecklistCaptureWorker)
    monkeypatch.setattr(labeling_module, "RealModePreflightWorker", FakeRealModePreflightWorker)
    original_resolve = labeling_module.resolve
    monkeypatch.setattr(
        labeling_module, "resolve",
        lambda value: corpus if value == "data/real_frames/checklist" else original_resolve(value),
    )
    page = LabelingPage(ctx, BusBridge())
    capture = capture_real_frame.save_capture(
        capture_real_frame.read_image(_add_frame(tmp_path)), corpus, "login",
        source_kind="fixture",
    )
    _complete_preflight(page, qapp)
    page._start_checklist()
    page._capture_checklist_current()
    page.checklist_worker.finish(capture)
    page._retake_checklist_previous()
    discarded_path = Path(page._checklist_discarded[0]["discarded_path"])
    page.close()
    page.deleteLater()
    qapp.processEvents()

    restored = LabelingPage(ctx, BusBridge())
    try:
        assert restored._checklist_active is True
        assert restored._checklist_index == 0
        assert restored._checklist_results == []
        assert len(restored._checklist_discarded) == 1
        assert Path(restored._checklist_discarded[0]["discarded_path"]) == discarded_path
        assert discarded_path.is_file()
    finally:
        restored.close()
        restored.deleteLater()
        qapp.processEvents()


def test_checklist_session_rejects_corrupt_progress(qapp, tmp_path, monkeypatch) -> None:
    corpus, ctx = _checklist_session_context(tmp_path, monkeypatch)
    session_path = corpus / labeling_module.CHECKLIST_SESSION_NAME
    original = b"{broken"
    session_path.write_bytes(original)

    page = LabelingPage(ctx, BusBridge())
    try:
        assert not page._checklist_active
        assert "进度读取失败" in page.checklist_session_hint.text()
        assert "JSONDecodeError" in page.checklist_session_hint.text()
        assert "已隔离" in page.checklist_session_hint.text()
        assert not session_path.exists()
        quarantined = page.checklist_quarantine_path
        assert quarantined is not None and quarantined.is_file()
        assert quarantined.read_bytes() == original

        _complete_preflight(page, qapp)
        assert page.btn_checklist_start.isEnabled()
        page._start_checklist()
        assert page._checklist_active is True
        assert session_path.is_file()
        assert quarantined.read_bytes() == original
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def _checklist_session_context(tmp_path, monkeypatch, labels=("login",)):
    corpus = tmp_path / "corpus"
    corpus.mkdir(parents=True, exist_ok=True)
    graph = SimpleNamespace(ids=lambda: list(labels), nodes={})
    store = Mock()
    store.label_stats.return_value = {"total": 0, "pending": 0, "per_kind": {}}
    ctx = SimpleNamespace(
        graph=graph, store=store, cfg=Config(), unknown_frames_dir=lambda: tmp_path,
    )
    monkeypatch.setattr(labeling_module, "ChecklistCaptureWorker", FakeChecklistCaptureWorker)
    monkeypatch.setattr(labeling_module, "RealModePreflightWorker", FakeRealModePreflightWorker)
    original_resolve = labeling_module.resolve
    monkeypatch.setattr(
        labeling_module, "resolve",
        lambda value: corpus if value == "data/real_frames/checklist" else original_resolve(value),
    )
    return corpus, ctx


def test_checklist_session_blocks_new_when_quarantine_fails(qapp, tmp_path, monkeypatch) -> None:
    corpus, ctx = _checklist_session_context(tmp_path, monkeypatch)
    session_path = corpus / labeling_module.CHECKLIST_SESSION_NAME
    session_path.write_text("{broken", encoding="utf-8")
    monkeypatch.setattr(Path, "replace", Mock(side_effect=OSError("quarantine denied")))

    page = LabelingPage(ctx, BusBridge())
    try:
        assert not page._checklist_active
        assert page._checklist_session_blocked is True
        assert page.checklist_quarantine_path is None
        assert session_path.is_file()
        assert "隔离失败" in page.checklist_session_hint.text()
        _complete_preflight(page, qapp)
        assert not page.btn_checklist_start.isEnabled()
        page._start_checklist()
        assert not page._checklist_active
        assert session_path.read_text(encoding="utf-8") == "{broken"
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


@pytest.mark.parametrize(
    ("mutation", "error_type"),
    [("missing", "FileNotFoundError"), ("modified", "ValueError"), ("outside", "ValueError")],
)
def test_checklist_session_rejects_invalid_capture_file(
    qapp, tmp_path, monkeypatch, mutation, error_type,
) -> None:
    corpus, ctx = _checklist_session_context(tmp_path, monkeypatch)
    image = capture_real_frame.read_image(_add_frame(tmp_path))
    if mutation == "outside":
        frame = _add_frame(tmp_path)
        path = str(frame)
        digest = hashlib.sha256(frame.read_bytes()).hexdigest()
    else:
        capture = capture_real_frame.save_capture(
            image, corpus, "login", source_kind="fixture",
        )
        path = capture["path"]
        digest = capture["sha256"]
    session = {
        "schema_version": 1,
        "active": True,
        "out_dir": str(corpus.resolve()),
        "index": 0,
        "results": [{
            "label": "login", "status": "captured", "path": path,
            "sha256": digest, "confirmed": False,
        }],
        "discarded": [],
        "queued": [],
    }
    (corpus / labeling_module.CHECKLIST_SESSION_NAME).write_text(
        json.dumps(session), encoding="utf-8",
    )
    if mutation == "missing":
        Path(path).unlink()
    elif mutation == "modified":
        Path(path).write_bytes(b"tampered")

    page = LabelingPage(ctx, BusBridge())
    try:
        assert not page._checklist_active
        assert "进度读取失败" in page.checklist_session_hint.text()
        assert error_type in page.checklist_session_hint.text()
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


@pytest.mark.parametrize("mutation", ["missing", "modified"])
def test_checklist_session_rejects_invalid_discarded_file(
    qapp, tmp_path, monkeypatch, mutation,
) -> None:
    corpus, ctx = _checklist_session_context(tmp_path, monkeypatch)
    capture = capture_real_frame.save_capture(
        capture_real_frame.read_image(_add_frame(tmp_path)), corpus, "login",
        source_kind="fixture",
    )
    discarded = capture_real_frame.discard_capture(
        capture["path"], capture["sha256"], corpus / capture_real_frame.MANIFEST_NAME,
    )
    session = {
        "schema_version": 1,
        "active": True,
        "out_dir": str(corpus.resolve()),
        "index": 0,
        "results": [],
        "discarded": [{"label": "login", "action": "moved_to_discarded", **discarded}],
        "queued": [],
    }
    (corpus / labeling_module.CHECKLIST_SESSION_NAME).write_text(
        json.dumps(session), encoding="utf-8",
    )
    discarded_path = Path(discarded["discarded_path"])
    if mutation == "missing":
        discarded_path.unlink()
    else:
        discarded_path.write_bytes(b"tampered")

    page = LabelingPage(ctx, BusBridge())
    try:
        assert not page._checklist_active
        assert "进度读取失败" in page.checklist_session_hint.text()
        expected = "FileNotFoundError" if mutation == "missing" else "SHA-256"
        assert expected in page.checklist_session_hint.text()
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_checklist_preflight_uses_wait_retry_config(labeling_page) -> None:
    page, _, app = labeling_page
    page.ctx.cfg.set("game.preflight_wait_seconds", 1.5)
    page.ctx.cfg.set("game.preflight_interval_seconds", 0.2)
    page.ctx.cfg.set("game.preflight_capture_attempts", 3)

    QTest.mouseClick(page.btn_checklist_preflight, Qt.LeftButton)
    app.processEvents()
    worker = page.preflight_worker

    assert worker.wait_seconds == 1.5
    assert worker.interval_seconds == 0.2
    assert worker.capture_attempt_limit == 3
    worker.fail("fixture: stop")
    app.processEvents()


def test_checklist_preflight_failure_blocks_start_and_can_retry(labeling_page) -> None:
    page, root, app = labeling_page
    page.checklist_out_dir = root / "checklist"
    QTest.mouseClick(page.btn_checklist_preflight, Qt.LeftButton)
    worker = page.preflight_worker
    worker.fail("GameWindowNotFoundError: 未找到游戏窗口")
    app.processEvents()

    assert page._preflight_ok is False
    assert not page.btn_checklist_start.isEnabled()
    assert "检查失败" in page.checklist_preflight_label.text()
    page._start_checklist()
    assert not page._checklist_active

    _complete_preflight(page, app)
    assert page.btn_checklist_start.isEnabled()


def test_checklist_preflight_unreadable_image_blocks_start(labeling_page) -> None:
    page, root, app = labeling_page
    page.checklist_out_dir = root / "checklist"
    QTest.mouseClick(page.btn_checklist_preflight, Qt.LeftButton)
    report = _preflight_report()
    report["path"] = str(root / "missing_preflight.png")
    page.preflight_worker.finish(report)
    app.processEvents()

    assert page._preflight_ok is False
    assert page.preflight_report is None
    assert not page.btn_checklist_start.isEnabled()
    assert "检查画面无法读取" in page.checklist_preflight_label.text()
