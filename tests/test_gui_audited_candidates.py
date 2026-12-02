"""审计候选复核 GUI 页面测试。"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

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
from astralpilot.gui import workers as worker_module
from astralpilot.gui.app import AstralWindow, _register_cjk_fonts
from astralpilot.gui.candidate_review import load_candidate_queue
from astralpilot.gui.pages import audited_candidates as page_module
from scripts import review_audited_candidate as review_module


class FakeLoadWorker(QObject):
    done = Signal(dict)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, manifest_path, parent=None) -> None:
        super().__init__(parent)
        self.manifest_path = str(manifest_path)
        self.running = False

    def start(self) -> None:
        self.running = True

    def isRunning(self) -> bool:
        return self.running

    def finish(self, payload: dict) -> None:
        self.running = False
        self.done.emit(payload)
        self.finished.emit()

    def fail(self, message: str) -> None:
        self.running = False
        self.failed.emit(message)
        self.finished.emit()


class FakeReviewWorker(QObject):
    done = Signal(dict)
    failed = Signal(str)
    finished = Signal()

    def __init__(
        self,
        manifest_path,
        *,
        sha256,
        decision,
        label,
        reviewer,
        note="",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.manifest_path = str(manifest_path)
        self.sha256 = sha256
        self.decision = decision
        self.label = label
        self.reviewer = reviewer
        self.note = note
        self.running = False

    def start(self) -> None:
        self.running = True

    def isRunning(self) -> bool:
        return self.running

    def finish(self, payload: dict) -> None:
        self.running = False
        self.done.emit(payload)
        self.finished.emit()

    def fail(self, message: str) -> None:
        self.running = False
        self.failed.emit(message)
        self.finished.emit()


class FakeImportWorker(QObject):
    done = Signal(dict)
    failed = Signal(str)
    finished = Signal()

    def __init__(
        self,
        decisions_path,
        *,
        sha256,
        corpus_dir,
        jsonl_path,
        dataset_dir,
        out_report_path,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.decisions_path = str(decisions_path)
        self.sha256 = sha256
        self.corpus_dir = str(corpus_dir)
        self.jsonl_path = str(jsonl_path)
        self.dataset_dir = str(dataset_dir)
        self.out_report_path = str(out_report_path)
        self.running = False

    def start(self) -> None:
        self.running = True

    def isRunning(self) -> bool:
        return self.running

    def finish(self, payload: dict) -> None:
        self.running = False
        self.done.emit(payload)
        self.finished.emit()

    def fail(self, message: str) -> None:
        self.running = False
        self.failed.emit(message)
        self.finished.emit()


class FakeEvaluationWorker(QObject):
    done = Signal(dict)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, import_root, *, out_path, nn_device="auto", min_known_rate=None, parent=None) -> None:
        super().__init__(parent)
        self.import_root = str(import_root)
        self.out_path = str(out_path)
        self.nn_device = nn_device
        self.min_known_rate = min_known_rate
        self.running = False

    def start(self) -> None:
        self.running = True

    def isRunning(self) -> bool:
        return self.running

    def finish(self, payload: dict) -> None:
        self.running = False
        self.done.emit(payload)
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


def make_queue(root: Path, labels=("dialog", "light_cone_detail")) -> tuple[Path, list[dict]]:
    queue_dir = root / "queue"
    frames = queue_dir / "frames"
    frames.mkdir(parents=True)
    records = []
    groups = {
        "dialog": ["Enter+旁听"],
        "light_cone_detail": ["光锥详情+叠影"],
        "daily_reward": ["实训奖励+确认"],
        "mail": ["邮件+一键领取"],
        "sign_in": ["每日签到"],
    }
    texts = {
        "dialog": ["Enter", "旁听"],
        "light_cone_detail": ["光锥详情", "叠影"],
        "daily_reward": ["实训奖励", "确认"],
        "mail": ["邮件", "一键领取"],
        "sign_in": ["每日签到"],
    }
    for index, label in enumerate(labels, start=1):
        frame = frames / f"candidate_{index}.png"
        assert cv2.imwrite(str(frame), np.full((180, 320, 3), index * 40, dtype=np.uint8))
        digest = hashlib.sha256(frame.read_bytes()).hexdigest()
        records.append({
            "sha256": digest,
            "proposed_label": label,
            "candidate_status": "strong",
            "review_status": "pending_review",
            "reviewed": False,
            "human_label": None,
            "reviewer": None,
            "review_note": "",
            "reviewed_at": None,
            "screen_id": label,
            "known": True,
            "confidence": 0.91,
            "width": 320,
            "height": 180,
            "matched_groups": groups[label],
            "ocr_texts": texts[label],
            "ocr_evidence": [
                {"text": text, "score": 0.99 - position * 0.01, "rect": [10 + position * 50, 10, 40, 20]}
                for position, text in enumerate(texts[label])
            ],
            "nn": {"known": False, "ood_score": 0.61, "labels": {label: 0.32}},
            "templates": [{"template_id": f"real/{label}/title", "score": 0.95, "rect": [1, 2, 30, 40]}],
            "sources": {"ocr": 1.0, "ocr_semantic": True, "nn": 0.32},
            "perception_wall_ms": 12.5,
            "game_window_connected": False,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
            "model_trained": False,
            "coverage_counted": False,
            "dataset_imported": False,
            "source_report": str(root / "source_report.json"),
            "source_report_sha256": "c" * 64,
            "source_path": str(frame),
            "frame_path": str(frame),
            "queued_at": "2026-11-27T00:00:00+00:00",
        })
    manifest = {
        "schema_version": 1,
        "mode": "audited_candidate_review",
        "source_report": str(root / "source_report.json"),
        "source_report_sha256": "c" * 64,
        "records": records,
    }
    path = queue_dir / "review_manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    return path, records


@pytest.fixture
def page(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(page_module, "AuditedCandidateLoadWorker", FakeLoadWorker)
    monkeypatch.setattr(page_module, "AuditedCandidateReviewWorker", FakeReviewWorker)
    monkeypatch.setattr(page_module, "AuditedCandidateImportWorker", FakeImportWorker)
    monkeypatch.setattr(page_module, "AuditedImportEvaluationWorker", FakeEvaluationWorker)
    monkeypatch.setattr(
        page_module,
        "resolve",
        lambda value: Path(value) if Path(value).is_absolute() else tmp_path / Path(value),
    )
    monkeypatch.setattr(review_module, "REVIEW_ROOT", tmp_path / "decisions")
    ctx = SimpleNamespace(cfg=Config())
    widget = page_module.AuditedCandidatesPage(ctx)
    widget.resize(1200, 1000)
    widget.show()
    qapp.processEvents()
    yield widget, qapp, tmp_path
    widget.close()
    widget.deleteLater()
    qapp.processEvents()


def process(app: QApplication) -> None:
    for _ in range(4):
        app.processEvents()


def load(page, manifest: Path) -> None:
    page.manifest_edit.setText(str(manifest))
    page._start_load()
    page.load_worker.finish(load_candidate_queue(manifest))
    process(QApplication.instance())


def review_result(page, decision: str = "accept") -> dict:
    record = page._selected_record()
    return {
        "sha256": record["sha256"],
        "decision": decision,
        "review_status": "reviewed" if decision == "accept" else "rejected",
        "human_label": page.label_edit.text().strip(),
        "reviewer": page.reviewer_edit.text().strip(),
        "decision_sha256": "d" * 64,
        "queue_manifest": page.queue["manifest"],
        "queue_manifest_sha256": page.queue["manifest_sha256"],
        "queue_manifest_unchanged": True,
        "coverage_counted": False,
        "dataset_imported": False,
        "model_trained": False,
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    }


def test_page_starts_readonly_without_candidates(page):
    widget, _, _ = page

    assert "不修改不可变队列" in widget.safety_title.text()
    assert "不发送键鼠输入" in widget.safety_title.text()
    assert widget.candidate_list.count() == 0
    assert widget.btn_review.isEnabled() is False
    assert widget.btn_import.isEnabled() is False


def test_load_queue_shows_image_ocr_nn_and_fusion_evidence(page):
    widget, app, tmp_path = page
    manifest, records = make_queue(tmp_path)

    load(widget, manifest)

    assert widget.queue["manifest_sha256"] == hashlib.sha256(manifest.read_bytes()).hexdigest()
    assert widget.candidate_list.count() == 2
    assert widget.selected_sha256 == records[0]["sha256"]
    assert widget.preview.pixmap() is not None
    evidence = widget.evidence.toPlainText()
    assert "proposed_label: dialog" in evidence
    assert "Enter" in evidence
    assert "NN:" in evidence
    assert "ocr_semantic" in evidence
    assert widget.label_edit.text() == "dialog"
    assert widget.btn_review.isEnabled() is True
    assert widget.btn_import.isEnabled() is False
    assert "待复核 2 条" in widget.load_status.text()


def test_select_candidate_updates_proposed_label(page):
    widget, _, tmp_path = page
    manifest, records = make_queue(tmp_path)
    load(widget, manifest)

    assert widget.select_candidate(records[1]["sha256"]) is True

    assert widget.label_edit.text() == "light_cone_detail"
    assert "光锥详情" in widget.evidence.toPlainText()
    assert widget.select_candidate("missing") is False


def test_blank_reviewer_and_test_only_are_blocked(page):
    widget, _, tmp_path = page
    manifest, _ = make_queue(tmp_path)
    load(widget, manifest)

    widget._start_review()
    assert widget.review_worker is None
    assert "reviewer 不能为空" in widget.review_status.text()

    widget.reviewer_edit.setText("test-reviewer")
    widget._start_review()
    assert widget.review_worker is None
    assert "test-only" in widget.review_status.text()

    widget.reviewer_edit.setText("alice")
    widget.note_edit.setText("test-only validation")
    widget._start_review()
    assert widget.review_worker is None
    assert "test-only" in widget.review_status.text()


def test_invalid_label_is_blocked(page):
    widget, _, tmp_path = page
    manifest, _ = make_queue(tmp_path)
    load(widget, manifest)
    widget.reviewer_edit.setText("alice")
    widget.label_edit.setText("bad label")

    widget._start_review()

    assert widget.review_worker is None
    assert "标签只能" in widget.review_status.text()


def test_arbitrary_label_is_blocked(page):
    widget, _, tmp_path = page
    manifest, _ = make_queue(tmp_path)
    load(widget, manifest)
    widget.reviewer_edit.setText("alice")
    widget.label_edit.setText("world")

    widget._start_review()

    assert widget.review_worker is None
    assert "白名单" in widget.review_status.text()


def test_label_correction_requires_note_and_allows_target_labels(page):
    widget, _, tmp_path = page
    manifest, _ = make_queue(tmp_path)
    load(widget, manifest)
    widget.reviewer_edit.setText("alice")
    widget.label_edit.setText("light_cone_detail")

    widget._start_review()
    assert widget.review_worker is None
    assert "必须填写备注" in widget.review_status.text()

    widget.note_edit.setText("人工确认为光锥详情")
    widget._start_review()
    assert widget.review_worker is not None
    assert widget.review_worker.label == "light_cone_detail"


def test_preview_uses_verified_bytes_snapshot(page):
    widget, _, tmp_path = page
    manifest, records = make_queue(tmp_path)
    load(widget, manifest)
    original_pixmap = widget.preview.pixmap()
    assert original_pixmap is not None

    Path(records[0]["frame_path"]).write_bytes(b"tampered")
    widget.records[0]["frame_path"] = str(tmp_path / "missing.png")
    widget._show_selected()

    assert widget.preview.pixmap() is not None
    assert widget.preview.pixmap().toImage() == original_pixmap.toImage()


def test_review_start_passes_only_selected_candidate_and_explicit_fields(page):
    widget, _, tmp_path = page
    manifest, records = make_queue(tmp_path)
    load(widget, manifest)
    widget.select_candidate(records[1]["sha256"])
    widget.reviewer_edit.setText("alice")
    widget.label_edit.setText("light_cone_detail")
    widget.note_edit.setText("confirmed detail page")
    widget.decision_combo.setCurrentIndex(widget.decision_combo.findData("reject"))

    widget._start_review()
    worker = widget.review_worker

    assert worker is not None, widget.review_status.text()
    assert worker.manifest_path == str(manifest)
    assert worker.sha256 == records[1]["sha256"]
    assert worker.decision == "reject"
    assert worker.label == "light_cone_detail"
    assert worker.reviewer == "alice"
    assert worker.note == "confirmed detail page"
    assert widget.btn_review.isEnabled() is False
    assert widget.btn_import.isEnabled() is False


def test_accept_decision_enables_separate_import(page):
    widget, app, tmp_path = page
    manifest, _ = make_queue(tmp_path)
    load(widget, manifest)
    widget.reviewer_edit.setText("alice")
    widget.note_edit.setText("confirmed dialog")
    widget._start_review()

    widget.review_worker.finish(review_result(widget, "accept"))
    process(app)

    assert widget._selected_decision()["decision"] == "accept"
    assert widget.btn_review.isEnabled() is False
    assert widget.btn_import.isEnabled() is True
    assert "已记录：accept" in widget.review_status.text()
    assert "accept" in widget.candidate_list.item(0).text()


def test_reject_decision_never_enables_import(page):
    widget, app, tmp_path = page
    manifest, _ = make_queue(tmp_path)
    load(widget, manifest)
    widget.reviewer_edit.setText("alice")
    widget.decision_combo.setCurrentIndex(widget.decision_combo.findData("reject"))
    widget._start_review()

    widget.review_worker.finish(review_result(widget, "reject"))
    process(app)

    assert widget._selected_decision()["decision"] == "reject"
    assert widget.btn_import.isEnabled() is False
    widget._start_import()
    assert widget.import_worker is None


def test_import_before_accept_does_not_start_worker(page):
    widget, _, tmp_path = page
    manifest, _ = make_queue(tmp_path)
    load(widget, manifest)

    widget._start_import()

    assert widget.import_worker is None
    assert widget.btn_import.isEnabled() is False


def test_import_start_uses_decision_and_per_candidate_paths(page):
    widget, app, tmp_path = page
    manifest, records = make_queue(tmp_path)
    load(widget, manifest)
    widget.reviewer_edit.setText("alice")
    widget._start_review()
    widget.review_worker.finish(review_result(widget, "accept"))
    process(app)
    widget.import_root_edit.setText(str(tmp_path / "published"))

    widget._start_import()
    worker = widget.import_worker
    digest = records[0]["sha256"]

    assert worker is not None
    assert worker.decisions_path == widget.queue["decisions_path"]
    assert worker.sha256 == digest
    assert worker.corpus_dir == str(tmp_path / "published" / "corpus")
    assert worker.jsonl_path == str(tmp_path / "published" / "imports" / digest / "labels.jsonl")
    assert worker.dataset_dir == str(tmp_path / "published" / "imports" / digest / "dataset")
    assert worker.out_report_path == str(tmp_path / "published" / "imports" / digest / "receipt.json")
    assert widget.btn_import.isEnabled() is False


def test_import_success_marks_selected_candidate_without_counting_coverage(page):
    widget, app, tmp_path = page
    manifest, records = make_queue(tmp_path)
    load(widget, manifest)
    widget.reviewer_edit.setText("alice")
    widget._start_review()
    widget.review_worker.finish(review_result(widget, "accept"))
    process(app)
    widget._start_import()

    widget.import_worker.finish({
        "sha256": records[0]["sha256"],
        "label": "dialog",
        "already_imported": False,
        "coverage_counted": False,
        "dataset_imported": True,
        "model_trained": False,
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    })
    process(app)

    assert records[0]["sha256"] in widget.imported_hashes
    assert widget.btn_import.isEnabled() is False
    assert "coverage_counted=false" in widget.import_status.text()
    assert "已导入" in widget.candidate_list.item(0).text()


def test_import_failure_allows_retry(page):
    widget, app, tmp_path = page
    manifest, _ = make_queue(tmp_path)
    load(widget, manifest)
    widget.reviewer_edit.setText("alice")
    widget._start_review()
    widget.review_worker.finish(review_result(widget, "accept"))
    process(app)
    widget._start_import()

    widget.import_worker.fail("ValueError: dataset not empty")
    process(app)

    assert widget.btn_import.isEnabled() is True
    assert "dataset not empty" in widget.import_status.text()


def test_load_failure_clears_candidates_and_keeps_actions_disabled(page):
    widget, app, tmp_path = page
    manifest, _ = make_queue(tmp_path)
    load(widget, manifest)

    widget._start_load()
    widget.load_worker.fail("ValueError: frame hash mismatch")
    process(app)

    assert widget.queue is None
    assert widget.candidate_list.count() == 0
    assert widget.btn_review.isEnabled() is False
    assert widget.btn_import.isEnabled() is False
    assert "frame hash mismatch" in widget.load_status.text()


@pytest.mark.parametrize("label", ["daily_reward", "mail", "sign_in"])
def test_loader_accepts_new_candidate_labels(tmp_path, monkeypatch, label):
    monkeypatch.setattr(review_module, "REVIEW_ROOT", tmp_path / "decisions")
    manifest, _ = make_queue(tmp_path, labels=(label,))

    payload = load_candidate_queue(manifest)

    assert payload["records"][0]["proposed_label"] == label
    assert payload["pending_review"] == 1
    assert payload["keyboard_mouse_input_sent"] is False


def test_loader_rejects_tampered_frame_before_gui_publish(tmp_path, monkeypatch):
    monkeypatch.setattr(review_module, "REVIEW_ROOT", tmp_path / "decisions")
    manifest, records = make_queue(tmp_path)
    Path(records[0]["frame_path"]).write_bytes(b"tampered")

    with pytest.raises(ValueError, match="哈希不一致"):
        load_candidate_queue(manifest)


def test_existing_decision_is_loaded_and_cannot_be_overwritten(page, tmp_path):
    widget, _, _ = page
    manifest, records = make_queue(tmp_path)
    result = review_module.review_audited_candidate(
        manifest,
        sha256=records[0]["sha256"],
        decision="accept",
        label="dialog",
        reviewer="alice",
        note="confirmed dialog",
    )
    assert result["queue_manifest_unchanged"] is True

    load(widget, manifest)

    widget_decision = widget._selected_decision()
    assert widget_decision is not None
    assert widget_decision["decision"] == "accept"
    assert widget.btn_review.isEnabled() is False
    assert widget.btn_import.isEnabled() is True
    assert widget.candidate_list.item(0).text().endswith("accept")


def test_test_only_decision_is_visible_but_not_importable(page, tmp_path):
    widget, _, _ = page
    manifest, records = make_queue(tmp_path)
    review_module.review_audited_candidate(
        manifest,
        sha256=records[0]["sha256"],
        decision="accept",
        label="dialog",
        reviewer="test-reviewer",
        note="test-only validation; not user human confirmation",
    )

    load(widget, manifest)

    assert widget._selected_decision()["decision"] == "accept"
    assert widget.btn_review.isEnabled() is False
    assert widget.btn_import.isEnabled() is False
    assert widget.candidate_list.item(0).text().endswith("test-only")


@pytest.mark.parametrize(("worker_kind", "timeout"), [("task", 8000), ("map", 3000), ("evaluation", 3000)])
def test_close_event_ignores_timeout_for_all_worker_kinds(worker_kind, timeout):
    worker = Mock()
    worker.isRunning.return_value = True
    worker.wait.return_value = False
    worker.abort_chain = Mock()
    worker.request_stop = Mock()
    shutdown = Mock()
    window = SimpleNamespace(
        dashboard=SimpleNamespace(timer=Mock()),
        ctx=SimpleNamespace(engine=None, shutdown=shutdown),
        tasks=SimpleNamespace(
            worker=worker if worker_kind == "task" else None,
            preflight_worker=None,
            step_worker=None,
        ),
        model=SimpleNamespace(info_worker=None, iter_worker=None),
        labeling=SimpleNamespace(preflight_worker=None, checklist_worker=None, coverage_worker=None),
        diagnostic=SimpleNamespace(
            worker=None,
            capture_worker=None,
            map_worker=worker if worker_kind == "map" else None,
        ),
        target_capture=SimpleNamespace(
            capture_worker=None,
            preflight_worker=None,
            import_worker=None,
            observer_worker=None,
        ),
        audited_candidates=SimpleNamespace(
            load_worker=None,
            review_worker=None,
            import_worker=None,
            evaluation_worker=worker if worker_kind == "evaluation" else None,
        ),
        bridge=SimpleNamespace(unsubscribe_all=Mock()),
        log_bridge=SimpleNamespace(detach=Mock()),
    )
    event = Mock()

    AstralWindow.closeEvent(window, event)

    worker.wait.assert_called_once_with(timeout)
    event.ignore.assert_called_once_with()
    shutdown.assert_not_called()
    window.bridge.unsubscribe_all.assert_not_called()
    window.log_bridge.detach.assert_not_called()


def test_evaluation_start_passes_paths_and_disables_controls(page):
    widget, _, tmp_path = page
    widget.import_root_edit.setText(str(tmp_path / "imports"))
    widget.evaluation_out_edit.setText(str(tmp_path / "evaluation.json"))

    widget._start_evaluation()
    worker = widget.evaluation_worker

    assert worker is not None
    assert worker.import_root == str(tmp_path / "imports")
    assert worker.out_path == str(tmp_path / "evaluation.json")
    assert worker.nn_device == "auto"
    assert worker.min_known_rate is None
    assert widget.btn_evaluation.isEnabled() is False
    assert widget.import_root_edit.isEnabled() is False
    assert "正在评测" in widget.evaluation_status.text()


def test_evaluation_threshold_is_forwarded(page):
    widget, _, tmp_path = page
    widget.import_root_edit.setText(str(tmp_path / "imports"))
    widget.evaluation_out_edit.setText(str(tmp_path / "evaluation.json"))
    widget.evaluation_threshold_edit.setText("0.95")

    widget._start_evaluation()

    assert widget.evaluation_worker is not None
    assert widget.evaluation_worker.min_known_rate == 0.95
    assert widget._evaluation_min_known_rate == 0.95


@pytest.mark.parametrize("value", ["-0.01", "1.01", "nan", "inf", "abc"])
def test_invalid_evaluation_threshold_does_not_start_worker(page, value):
    widget, _, _ = page
    widget.evaluation_threshold_edit.setText(value)

    widget._start_evaluation()

    assert widget.evaluation_worker is None
    assert "0 到 1" in widget.evaluation_status.text()


def test_threshold_change_invalidates_previous_report(page):
    widget, app, _ = page
    widget.evaluation_threshold_edit.setText("0.95")
    widget._start_evaluation()
    widget.evaluation_worker.finish({
        "status": "real_imports_evaluated",
        "real_samples": 1,
        "min_known_rate": 0.95,
        "evaluation_passed": True,
        "real_evaluation_passed": True,
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "model_trained": False,
        "coverage_counted": False,
        "dataset_imported": False,
        "corpus_created": False,
    })
    process(app)
    assert "真实评测通过" in widget.evaluation_status.text()

    widget.evaluation_threshold_edit.setText("0.99")

    assert widget.evaluation_report is None
    assert widget.evaluation_status.text() == "尚未评测"


def test_worker_forwards_threshold_to_evaluator(monkeypatch, tmp_path):
    calls = []

    def fake_evaluate(*args, **kwargs):
        calls.append((args, kwargs))
        return {"status": "no_user_confirmed_imports"}

    monkeypatch.setattr(
        "scripts.evaluate_reviewed_candidate_imports.evaluate_reviewed_imports",
        fake_evaluate,
    )
    worker = worker_module.AuditedImportEvaluationWorker(
        tmp_path / "imports",
        out_path=tmp_path / "evaluation.json",
        min_known_rate=0.95,
    )
    results = []
    worker.done.connect(results.append)

    worker.run()

    assert calls[0][1]["min_known_rate"] == 0.95
    assert calls[0][1]["allow_fixtures"] is False
    assert results == [{"status": "no_user_confirmed_imports"}]


@pytest.mark.parametrize("value", [-0.01, 1.01, float("nan"), float("inf")])
def test_worker_rejects_invalid_threshold(tmp_path, value):
    with pytest.raises(ValueError, match="0 到 1"):
        worker_module.AuditedImportEvaluationWorker(
            tmp_path / "imports",
            out_path=tmp_path / "evaluation.json",
            min_known_rate=value,
        )


def test_zero_real_import_evaluation_is_shown_as_fail_closed(page):
    widget, app, _ = page
    widget._start_evaluation()
    widget.evaluation_worker.finish({
        "schema_version": 1,
        "mode": "reviewed_candidate_import_evaluation",
        "status": "no_user_confirmed_imports",
        "receipts_seen": 0,
        "samples_loaded": 0,
        "real_samples": 0,
        "fixture_samples": 0,
        "evaluation_passed": False,
        "real_evaluation_passed": False,
        "summary": {"samples": 0, "known_match_rate": 0.0},
        "ood": {"samples_with_ood": 0, "mean": None},
        "errors": [],
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "model_trained": False,
        "coverage_counted": False,
        "dataset_imported": False,
        "corpus_created": False,
    })
    process(app)

    assert widget.evaluation_report["status"] == "no_user_confirmed_imports"
    assert "真实评测未通过" in widget.evaluation_status.text()
    assert '"real_samples": 0' in widget.evaluation_detail.toPlainText()
    assert widget.btn_evaluation.isEnabled() is True


@pytest.mark.parametrize("field", ["import_root_edit", "evaluation_out_edit"])
def test_changing_evaluation_path_invalidates_previous_report(page, field):
    widget, app, _ = page
    widget._start_evaluation()
    widget.evaluation_worker.finish({
        "status": "no_user_confirmed_imports",
        "real_samples": 0,
        "evaluation_passed": False,
        "real_evaluation_passed": False,
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "model_trained": False,
        "coverage_counted": False,
        "dataset_imported": False,
        "corpus_created": False,
    })
    process(app)

    getattr(widget, field).setText("data/another_path")

    assert widget.evaluation_report is None
    assert widget.evaluation_status.text() == "尚未评测"


def test_evaluation_result_from_changed_path_is_discarded(page):
    widget, app, _ = page
    widget._start_evaluation()
    widget.import_root_edit.setText("data/another_import_root")
    widget.evaluation_worker.finish({
        "status": "no_user_confirmed_imports",
        "real_samples": 0,
        "evaluation_passed": False,
        "real_evaluation_passed": False,
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "model_trained": False,
        "coverage_counted": False,
        "dataset_imported": False,
        "corpus_created": False,
    })
    process(app)

    assert widget.evaluation_report is None
    assert widget.evaluation_status.text() == "尚未评测"


def test_real_evaluation_without_threshold_is_not_shown_as_passed(page):
    widget, app, _ = page
    widget._start_evaluation()
    widget.evaluation_worker.finish({
        "status": "real_imports_evaluated",
        "real_samples": 1,
        "min_known_rate": None,
        "evaluation_passed": True,
        "real_evaluation_passed": False,
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "model_trained": False,
        "coverage_counted": False,
        "dataset_imported": False,
        "corpus_created": False,
    })
    process(app)

    assert "未设通过阈值" in widget.evaluation_status.text()
    assert "真实评测通过" not in widget.evaluation_status.text()


@pytest.mark.parametrize("unsafe_value", [True, None, "false", 0, ...])
def test_evaluation_rejects_unsafe_result_contract(page, unsafe_value):
    widget, app, _ = page
    widget._start_evaluation()
    report = {
        "status": "real_imports_evaluated",
        "real_evaluation_passed": True,
        "model_trained": unsafe_value,
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "coverage_counted": False,
        "dataset_imported": False,
        "corpus_created": False,
    }
    if unsafe_value is ...:
        report.pop("model_trained")
    widget.evaluation_worker.finish(report)
    process(app)

    assert widget.evaluation_report is None
    assert "安全契约不一致" in widget.evaluation_status.text()
    assert widget.btn_evaluation.isEnabled() is True


def test_evaluation_failure_recovers_controls(page):
    widget, app, _ = page
    widget._start_evaluation()
    widget.evaluation_worker.fail("RuntimeError: evaluation failed")
    process(app)

    assert widget.evaluation_report is None
    assert "evaluation failed" in widget.evaluation_status.text()
    assert widget.btn_evaluation.isEnabled() is True


def test_evaluation_is_blocked_while_review_worker_is_running(page):
    widget, _, tmp_path = page
    manifest, _ = make_queue(tmp_path)
    load(widget, manifest)
    widget.reviewer_edit.setText("alice")
    widget._start_review()

    widget._start_evaluation()

    assert widget.evaluation_worker is None
    assert widget.btn_evaluation.isEnabled() is False
