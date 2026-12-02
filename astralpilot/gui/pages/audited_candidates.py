"""审计候选逐条人工复核与显式导入页面。"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CardWidget,
    ComboBox,
    PrimaryPushButton,
    PushButton,
    StrongBodyLabel,
    SubtitleLabel,
)

from astralpilot.core.config import resolve
from astralpilot.gui.candidate_review import (
    DEFAULT_IMPORT_ROOT,
    DEFAULT_MANIFEST,
    TARGET_LABELS,
    candidate_evidence_text,
    candidate_import_paths,
    decision_is_importable,
)
from astralpilot.gui.context import GuiContext
from astralpilot.gui.pages import PageBase
from astralpilot.gui.utils import short
from astralpilot.gui.workers import (
    AuditedCandidateImportWorker,
    AuditedCandidateLoadWorker,
    AuditedCandidateReviewWorker,
    AuditedImportEvaluationWorker,
)


class AuditedCandidatesPage(PageBase):
    """只修改队列外复核决定；语料导入必须再次显式确认。"""

    def __init__(self, ctx: GuiContext, parent: QWidget | None = None) -> None:
        super().__init__("候选复核", parent)
        self.ctx = ctx
        self.setObjectName("auditedCandidatesPage")
        self.load_worker: AuditedCandidateLoadWorker | None = None
        self.review_worker: AuditedCandidateReviewWorker | None = None
        self.import_worker: AuditedCandidateImportWorker | None = None
        self.evaluation_worker: AuditedImportEvaluationWorker | None = None
        self.evaluation_report: dict[str, Any] | None = None
        self._evaluation_root: Path | None = None
        self._evaluation_out: Path | None = None
        self._evaluation_min_known_rate: float | None = None
        self.queue: dict[str, Any] | None = None
        self.records: list[dict[str, Any]] = []
        self.decisions: dict[str, dict[str, Any]] = {}
        self.imported_hashes: set[str] = set()
        self.selected_sha256 = ""
        self._build_ui()
        self._update_controls()
        self.finish()

    def _build_ui(self) -> None:
        safety = CardWidget(self.body)
        sv = QVBoxLayout(safety)
        self.safety_title = StrongBodyLabel(
            "人工复核：不修改不可变队列，不连接游戏，不发送键鼠输入",
            safety,
        )
        sv.addWidget(self.safety_title)
        self.safety_label = CaptionLabel(
            "每条候选必须由你输入 reviewer、选择 accept/reject 并确认标签。"
            "写入复核决定不会导入语料；只有显式 accept 后才能第二次点击导入。"
            "test-only 决定、未复核候选和 reject 候选不得发布。",
            safety,
        )
        self.safety_label.setWordWrap(True)
        sv.addWidget(self.safety_label)
        self.add_widget(safety)

        load_card = CardWidget(self.body)
        lv = QVBoxLayout(load_card)
        load_row = QHBoxLayout()
        load_row.addWidget(BodyLabel("复核清单", load_card))
        self.manifest_edit = QLineEdit(DEFAULT_MANIFEST, load_card)
        load_row.addWidget(self.manifest_edit, stretch=1)
        self.btn_load = PrimaryPushButton("加载并校验队列", load_card)
        self.btn_load.clicked.connect(self._start_load)
        load_row.addWidget(self.btn_load)
        lv.addLayout(load_row)
        self.load_status = StrongBodyLabel("尚未加载候选队列", load_card)
        self.load_status.setWordWrap(True)
        lv.addWidget(self.load_status)
        self.queue_hash_label = CaptionLabel("队列 SHA-256：—", load_card)
        self.queue_hash_label.setWordWrap(True)
        lv.addWidget(self.queue_hash_label)
        self.add_widget(load_card)

        content = QHBoxLayout()
        list_card = CardWidget(self.body)
        list_layout = QVBoxLayout(list_card)
        list_layout.addWidget(SubtitleLabel("候选列表", list_card))
        self.candidate_list = QListWidget(list_card)
        self.candidate_list.setMinimumWidth(280)
        self.candidate_list.currentItemChanged.connect(self._on_current_item_changed)
        list_layout.addWidget(self.candidate_list, stretch=1)
        content.addWidget(list_card, stretch=2)

        detail_card = CardWidget(self.body)
        detail_layout = QVBoxLayout(detail_card)
        detail_layout.addWidget(SubtitleLabel("候选原图与识别证据", detail_card))
        self.preview = QLabel(detail_card)
        self.preview.setMinimumSize(640, 360)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet("background:#101014;border-radius:8px;color:#8a8a8e;")
        self.preview.setText("尚未选择候选")
        detail_layout.addWidget(self.preview)
        self.evidence = QPlainTextEdit(detail_card)
        self.evidence.setReadOnly(True)
        self.evidence.setMinimumHeight(190)
        detail_layout.addWidget(self.evidence)
        content.addWidget(detail_card, stretch=5)
        self.add_layout(content)

        review_card = CardWidget(self.body)
        rv = QVBoxLayout(review_card)
        rv.addWidget(SubtitleLabel("显式人工复核", review_card))
        reviewer_row = QHBoxLayout()
        reviewer_row.addWidget(BodyLabel("reviewer", review_card))
        self.reviewer_edit = QLineEdit(review_card)
        self.reviewer_edit.setPlaceholderText("输入复核人姓名或唯一标识")
        reviewer_row.addWidget(self.reviewer_edit, stretch=1)
        reviewer_row.addWidget(BodyLabel("决定", review_card))
        self.decision_combo = ComboBox(review_card)
        self.decision_combo.addItem("accept（接受标签）")
        self.decision_combo.setItemData(0, "accept")
        self.decision_combo.addItem("reject（拒绝候选）")
        self.decision_combo.setItemData(1, "reject")
        reviewer_row.addWidget(self.decision_combo)
        rv.addLayout(reviewer_row)

        label_row = QHBoxLayout()
        label_row.addWidget(BodyLabel("人工标签", review_card))
        self.label_edit = QLineEdit(review_card)
        self.label_edit.setPlaceholderText("仅字母、数字、短横线和下划线")
        label_row.addWidget(self.label_edit, stretch=1)
        label_row.addWidget(BodyLabel("备注", review_card))
        self.note_edit = QLineEdit(review_card)
        label_row.addWidget(self.note_edit, stretch=2)
        rv.addLayout(label_row)

        review_actions = QHBoxLayout()
        self.btn_review = PrimaryPushButton("写入复核决定", review_card)
        self.btn_review.clicked.connect(self._start_review)
        review_actions.addWidget(self.btn_review)
        self.review_status = CaptionLabel("尚未写入复核决定", review_card)
        self.review_status.setWordWrap(True)
        review_actions.addWidget(self.review_status, stretch=1)
        rv.addLayout(review_actions)
        self.add_widget(review_card)

        import_card = CardWidget(self.body)
        iv = QVBoxLayout(import_card)
        iv.addWidget(SubtitleLabel("独立显式导入", import_card))
        root_row = QHBoxLayout()
        root_row.addWidget(BodyLabel("发布根目录", import_card))
        self.import_root_edit = QLineEdit(DEFAULT_IMPORT_ROOT, import_card)
        self.import_root_edit.textChanged.connect(self._update_import_paths)
        self.import_root_edit.textChanged.connect(self._invalidate_evaluation_report)
        root_row.addWidget(self.import_root_edit, stretch=1)
        iv.addLayout(root_row)
        self.import_paths_label = CaptionLabel("发布路径：—", import_card)
        self.import_paths_label.setWordWrap(True)
        iv.addWidget(self.import_paths_label)
        import_actions = QHBoxLayout()
        self.btn_import = PushButton("校验并导入训练集", import_card)
        self.btn_import.clicked.connect(self._start_import)
        import_actions.addWidget(self.btn_import)
        self.import_status = CaptionLabel("尚未导入", import_card)
        self.import_status.setWordWrap(True)
        import_actions.addWidget(self.import_status, stretch=1)
        iv.addLayout(import_actions)
        self.add_widget(import_card)

        evaluation_card = CardWidget(self.body)
        evaluation_card.setStyleSheet("QLabel{color:#202020;}")
        ev = QVBoxLayout(evaluation_card)
        evaluation_title = SubtitleLabel("已复核导入评测（不自动训练）", evaluation_card)
        evaluation_title.setStyleSheet("color:#202020;")
        ev.addWidget(evaluation_title)
        evaluation_path_row = QHBoxLayout()
        evaluation_path_label = BodyLabel("评测报告", evaluation_card)
        evaluation_path_label.setStyleSheet("color:#202020;")
        evaluation_path_row.addWidget(evaluation_path_label)
        self.evaluation_out_edit = QLineEdit(
            "data/reports/gui_reviewed_import_evaluation/evaluation.json",
            evaluation_card,
        )
        self.evaluation_out_edit.textChanged.connect(self._invalidate_evaluation_report)
        evaluation_path_row.addWidget(self.evaluation_out_edit, stretch=1)
        ev.addLayout(evaluation_path_row)
        threshold_row = QHBoxLayout()
        threshold_label = BodyLabel("known 匹配率阈值（留空不判定通过）", evaluation_card)
        threshold_label.setStyleSheet("color:#202020;")
        threshold_row.addWidget(threshold_label)
        self.evaluation_threshold_edit = QLineEdit(evaluation_card)
        self.evaluation_threshold_edit.setPlaceholderText("0.00–1.00，例如 0.95")
        self.evaluation_threshold_edit.setMaximumWidth(180)
        self.evaluation_threshold_edit.textChanged.connect(self._invalidate_evaluation_report)
        threshold_row.addWidget(self.evaluation_threshold_edit)
        threshold_row.addStretch(1)
        ev.addLayout(threshold_row)
        evaluation_actions = QHBoxLayout()
        self.btn_evaluation = PrimaryPushButton("评测已导入候选", evaluation_card)
        self.btn_evaluation.clicked.connect(self._start_evaluation)
        evaluation_actions.addWidget(self.btn_evaluation)
        self.evaluation_status = BodyLabel("尚未评测", evaluation_card)
        self.evaluation_status.setStyleSheet("color:#202020;")
        self.evaluation_status.setWordWrap(True)
        evaluation_actions.addWidget(self.evaluation_status, stretch=1)
        ev.addLayout(evaluation_actions)
        self.evaluation_detail = QPlainTextEdit(evaluation_card)
        self.evaluation_detail.setReadOnly(True)
        self.evaluation_detail.setMinimumHeight(150)
        self.evaluation_detail.setPlainText(
            "只评测显式 accept 的真实导入；fixture/test-only 不计真实覆盖。\n"
            "零真实导入会显示 no_user_confirmed_imports，不会给出真实性能结论。"
        )
        ev.addWidget(self.evaluation_detail)
        self.add_widget(evaluation_card)

    def _busy(self) -> bool:
        return any(
            worker is not None and worker.isRunning()
            for worker in (
                self.load_worker,
                self.review_worker,
                self.import_worker,
                self.evaluation_worker,
            )
        )

    def _selected_record(self) -> dict[str, Any] | None:
        return next(
            (item for item in self.records if item.get("sha256") == self.selected_sha256),
            None,
        )

    def _selected_decision(self) -> dict[str, Any] | None:
        return self.decisions.get(self.selected_sha256)

    def _can_review(self) -> bool:
        return bool(
            not self._busy()
            and self.queue is not None
            and self._selected_record() is not None
            and self._selected_decision() is None
            and self.selected_sha256 not in self.imported_hashes
        )

    def _can_import(self) -> bool:
        decision = self._selected_decision()
        return bool(
            not self._busy()
            and self.queue is not None
            and decision is not None
            and decision_is_importable(decision)
            and self.selected_sha256 not in self.imported_hashes
        )

    def _update_controls(self) -> None:
        busy = self._busy()
        self.manifest_edit.setEnabled(not busy)
        self.btn_load.setEnabled(not busy)
        self.candidate_list.setEnabled(not busy)
        editable = self._can_review()
        self.reviewer_edit.setEnabled(editable)
        self.decision_combo.setEnabled(editable)
        self.label_edit.setEnabled(editable)
        self.note_edit.setEnabled(editable)
        self.btn_review.setEnabled(editable)
        self.import_root_edit.setEnabled(not busy)
        self.btn_import.setEnabled(self._can_import())
        self.evaluation_out_edit.setEnabled(not busy)
        self.evaluation_threshold_edit.setEnabled(not busy)
        self.btn_evaluation.setEnabled(not busy)

    def _start_load(self) -> None:
        if self._busy():
            return
        raw_path = self.manifest_edit.text().strip()
        if not raw_path:
            self.load_status.setText("复核清单路径不能为空")
            return
        self.queue = None
        self.records = []
        self.decisions = {}
        self.imported_hashes.clear()
        self.selected_sha256 = ""
        self.candidate_list.clear()
        self.preview.clear()
        self.preview.setText("正在校验队列…")
        self.evidence.clear()
        self.queue_hash_label.setText("队列 SHA-256：正在计算…")
        self.review_status.setText("尚未写入复核决定")
        self.import_status.setText("尚未导入")
        self.load_status.setText("正在只读校验候选帧与复核决定…")
        worker = AuditedCandidateLoadWorker(resolve(raw_path), parent=self)
        self.load_worker = worker
        worker.done.connect(self._on_load_done)
        worker.failed.connect(self._on_load_failed)
        worker.finished.connect(self._update_controls)
        worker.start()
        self._update_controls()

    def _on_load_done(self, payload: dict[str, Any]) -> None:
        if any(payload.get(key) is not False for key in (
            "game_window_connected",
            "input_controller_created",
            "keyboard_mouse_input_sent",
            "model_trained",
            "coverage_counted",
            "dataset_imported",
        )):
            self._on_load_failed("队列加载结果缺少只读安全证据")
            return
        self.queue = payload
        self.records = list(payload.get("records", []))
        self.decisions = {
            item["sha256"]: item for item in payload.get("decisions", [])
        }
        self.queue_hash_label.setText(f"队列 SHA-256：{payload.get('manifest_sha256')}")
        self.load_status.setText(
            f"已校验 {len(self.records)} 条候选；"
            f"待复核 {payload.get('pending_review', 0)} 条；未修改队列"
        )
        self._refresh_list()
        if self.records:
            self.select_candidate(self.records[0]["sha256"])
        else:
            self.preview.setText("队列没有候选")
        self._update_controls()

    def _on_load_failed(self, message: str) -> None:
        self.queue = None
        self.records = []
        self.decisions = {}
        self.candidate_list.clear()
        self.preview.clear()
        self.preview.setText("队列校验失败")
        self.load_status.setText(f"加载失败：{short(message, 360)}")
        self.queue_hash_label.setText("队列 SHA-256：—")
        self._update_controls()

    def _refresh_list(self) -> None:
        selected = self.selected_sha256
        self.candidate_list.blockSignals(True)
        self.candidate_list.clear()
        for record in self.records:
            digest = str(record.get("sha256") or "")
            decision = self.decisions.get(digest)
            if digest in self.imported_hashes:
                state = "已导入"
            elif decision is not None:
                state = (
                    str(decision.get("decision"))
                    if decision.get("decision") == "reject" or decision_is_importable(decision)
                    else "test-only"
                )
            else:
                state = "待复核"
            item = QListWidgetItem(
                f"{record.get('proposed_label')} | {digest[:12]} | {state}",
                self.candidate_list,
            )
            item.setData(Qt.UserRole, digest)
        self.candidate_list.blockSignals(False)
        if selected:
            self.select_candidate(selected)

    def select_candidate(self, digest: str) -> bool:
        for index in range(self.candidate_list.count()):
            item = self.candidate_list.item(index)
            if item.data(Qt.UserRole) == digest:
                self.candidate_list.setCurrentItem(item)
                return True
        return False

    def _on_current_item_changed(self, item: QListWidgetItem | None, previous: QListWidgetItem | None) -> None:
        if item is None:
            self.selected_sha256 = ""
            self._update_controls()
            return
        self.selected_sha256 = str(item.data(Qt.UserRole) or "")
        self._show_selected()
        self._update_controls()

    def _show_selected(self) -> None:
        record = self._selected_record()
        if record is None:
            return
        self.evidence.setPlainText(candidate_evidence_text(record))
        self.label_edit.setText(str(record.get("proposed_label") or ""))
        self.decision_combo.setCurrentIndex(self.decision_combo.findData("accept"))
        self.note_edit.clear()
        decision = self._selected_decision()
        if decision is None:
            self.review_status.setText("尚未写入复核决定")
        else:
            self.review_status.setText(
                f"已记录：{decision.get('decision')} | {decision.get('human_label')} | "
                f"{decision.get('reviewer')} | {decision.get('decision_sha256')}"
            )
        if self.selected_sha256 in self.imported_hashes:
            self.import_status.setText("已导入；coverage_counted=false；不重复发布")
        else:
            self.import_status.setText("尚未导入")
        self._update_import_paths()
        self._show_preview(str(record.get("sha256") or ""))

    def _show_preview(self, digest: str) -> None:
        frame_bytes = self.queue.get("frame_bytes_by_sha", {}).get(digest) if self.queue else None
        pixmap = QPixmap()
        if frame_bytes is not None:
            pixmap.loadFromData(frame_bytes, "PNG")
        if pixmap.isNull():
            self.preview.setText("候选原图无法解码")
            return
        self.preview.setPixmap(pixmap.scaled(
            self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation,
        ))

    def _start_review(self) -> None:
        if not self._can_review() or self.queue is None:
            return
        record = self._selected_record()
        if record is None:
            return
        reviewer = self.reviewer_edit.text().strip()
        label = self.label_edit.text().strip()
        note = self.note_edit.text().strip()
        decision = str(self.decision_combo.currentData() or "")
        if not reviewer:
            self.review_status.setText("reviewer 不能为空")
            return
        if reviewer.lower() == "test-reviewer":
            self.review_status.setText("test-only reviewer 不得写入真实复核决定")
            return
        if "test-only" in note.lower() or "not user human confirmation" in note.lower():
            self.review_status.setText("test-only 备注不得写入真实复核决定")
            return
        if not re.fullmatch(r"[A-Za-z0-9_-]+", label):
            self.review_status.setText("标签只能包含字母、数字、短横线和下划线")
            return
        if label not in TARGET_LABELS:
            self.review_status.setText("标签不在已注册白名单中")
            return
        if label != record.get("proposed_label") and not note:
            self.review_status.setText("人工标签与建议不同，必须填写备注说明纠正原因")
            return
        if decision not in ("accept", "reject"):
            self.review_status.setText("决定只能为 accept/reject")
            return
        self.review_status.setText("正在写入单条复核决定…")
        worker = AuditedCandidateReviewWorker(
            self.queue["manifest"],
            sha256=record["sha256"],
            decision=decision,
            label=label,
            reviewer=reviewer,
            note=note,
            parent=self,
        )
        self.review_worker = worker
        worker.done.connect(self._on_review_done)
        worker.failed.connect(self._on_review_failed)
        worker.finished.connect(self._update_controls)
        worker.start()
        self._update_controls()

    def _on_review_done(self, result: dict[str, Any]) -> None:
        digest = str(result.get("sha256") or "")
        if (
            self.queue is None
            or digest != self.selected_sha256
            or result.get("queue_manifest_sha256") != self.queue.get("manifest_sha256")
            or result.get("queue_manifest_unchanged") is not True
            or result.get("coverage_counted") is not False
            or result.get("dataset_imported") is not False
            or result.get("model_trained") is not False
            or result.get("game_window_connected") is not False
            or result.get("input_controller_created") is not False
            or result.get("keyboard_mouse_input_sent") is not False
        ):
            self._on_review_failed("复核结果与当前队列或安全契约不一致")
            return
        decision = {
            "sha256": digest,
            "decision": result.get("decision"),
            "review_status": result.get("review_status"),
            "reviewed": True,
            "human_label": result.get("human_label"),
            "reviewer": result.get("reviewer"),
            "review_note": self.note_edit.text().strip(),
            "decision_sha256": result.get("decision_sha256"),
        }
        self.decisions[digest] = decision
        self.review_status.setText(
            f"复核已落盘：{result.get('decision')} | {result.get('decision_sha256')}"
        )
        self._refresh_list()
        self.select_candidate(digest)
        self._update_controls()

    def _on_review_failed(self, message: str) -> None:
        self.review_status.setText(f"复核失败：{short(message, 360)}")
        self._update_controls()

    def _update_import_paths(self) -> None:
        raw_root = self.import_root_edit.text().strip()
        if not raw_root or not self.selected_sha256:
            self.import_paths_label.setText("发布路径：—")
            return
        try:
            paths = candidate_import_paths(resolve(raw_root), self.selected_sha256)
        except ValueError as exc:
            self.import_paths_label.setText(f"发布路径无效：{exc}")
            return
        self.import_paths_label.setText(
            f"语料：{paths['corpus_dir']}\n"
            f"JSONL：{paths['jsonl_path']}\n"
            f"数据集：{paths['dataset_dir']}\n"
            f"回执：{paths['out_report_path']}"
        )

    def _start_import(self) -> None:
        if not self._can_import() or self.queue is None:
            return
        decision = self._selected_decision()
        if decision is None:
            return
        raw_root = self.import_root_edit.text().strip()
        if not raw_root:
            self.import_status.setText("发布根目录不能为空")
            return
        try:
            paths = candidate_import_paths(resolve(raw_root), self.selected_sha256)
        except ValueError as exc:
            self.import_status.setText(f"发布路径无效：{exc}")
            return
        self.import_status.setText("正在校验并导入单条已接受候选…")
        worker = AuditedCandidateImportWorker(
            self.queue["decisions_path"],
            sha256=self.selected_sha256,
            corpus_dir=paths["corpus_dir"],
            jsonl_path=paths["jsonl_path"],
            dataset_dir=paths["dataset_dir"],
            out_report_path=paths["out_report_path"],
            parent=self,
        )
        self.import_worker = worker
        worker.done.connect(self._on_import_done)
        worker.failed.connect(self._on_import_failed)
        worker.finished.connect(self._update_controls)
        worker.start()
        self._update_controls()

    def _on_import_done(self, result: dict[str, Any]) -> None:
        digest = str(result.get("sha256") or "")
        if (
            digest != self.selected_sha256
            or result.get("coverage_counted") is not False
            or result.get("dataset_imported") is not True
            or result.get("model_trained") is not False
            or result.get("game_window_connected") is not False
            or result.get("input_controller_created") is not False
            or result.get("keyboard_mouse_input_sent") is not False
        ):
            self._on_import_failed("导入结果与只读/未训练安全契约不一致")
            return
        self.imported_hashes.add(digest)
        self.import_status.setText(
            f"导入完成：{result.get('label')} | already_imported={result.get('already_imported')} | "
            f"coverage_counted=false"
        )
        self._refresh_list()
        self.select_candidate(digest)
        self._update_controls()

    def _on_import_failed(self, message: str) -> None:
        self.import_status.setText(f"导入失败：{short(message, 360)}")
        self._update_controls()

    def _invalidate_evaluation_report(self) -> None:
        self.evaluation_report = None
        self._evaluation_root = None
        self._evaluation_out = None
        self._evaluation_min_known_rate = None
        self.evaluation_status.setText("尚未评测")
        self.evaluation_detail.setPlainText(
            "只评测显式 accept 的真实导入；fixture/test-only 不计真实覆盖。\n"
            "零真实导入会显示 no_user_confirmed_imports，不会给出真实性能结论。"
        )

    def _evaluation_matches_current_paths(self) -> bool:
        if self._evaluation_root is None or self._evaluation_out is None:
            return False
        raw_root = self.import_root_edit.text().strip()
        raw_out = self.evaluation_out_edit.text().strip()
        raw_threshold = self.evaluation_threshold_edit.text().strip()
        try:
            threshold = float(raw_threshold) if raw_threshold else None
        except ValueError:
            return False
        return bool(
            raw_root
            and raw_out
            and resolve(raw_root) == self._evaluation_root
            and resolve(raw_out) == self._evaluation_out
            and threshold == self._evaluation_min_known_rate
        )

    def _start_evaluation(self) -> None:
        if self._busy():
            return
        raw_root = self.import_root_edit.text().strip()
        raw_out = self.evaluation_out_edit.text().strip()
        if not raw_root:
            self.evaluation_status.setText("发布根目录不能为空")
            return
        if not raw_out:
            self.evaluation_status.setText("评测报告路径不能为空")
            return
        raw_threshold = self.evaluation_threshold_edit.text().strip()
        try:
            threshold = float(raw_threshold) if raw_threshold else None
        except ValueError:
            self.evaluation_status.setText("known 匹配率阈值必须是 0 到 1 之间的有限数")
            return
        if threshold is not None and (not math.isfinite(threshold) or not 0 <= threshold <= 1):
            self.evaluation_status.setText("known 匹配率阈值必须是 0 到 1 之间的有限数")
            return
        self._invalidate_evaluation_report()
        self._evaluation_root = resolve(raw_root)
        self._evaluation_out = resolve(raw_out)
        self._evaluation_min_known_rate = threshold
        self.evaluation_status.setText("正在评测已复核候选导入…")
        self.evaluation_detail.setPlainText(
            "只评测显式 accept 的真实导入；fixture/test-only 不计真实覆盖。\n"
            "评测期间不会训练或部署模型。"
        )
        worker = AuditedImportEvaluationWorker(
            self._evaluation_root,
            out_path=self._evaluation_out,
            min_known_rate=self._evaluation_min_known_rate,
            parent=self,
        )
        self.evaluation_worker = worker
        worker.done.connect(self._on_evaluation_done)
        worker.failed.connect(self._on_evaluation_failed)
        worker.finished.connect(self._update_controls)
        worker.start()
        self._update_controls()

    def _on_evaluation_done(self, report: dict[str, Any]) -> None:
        if not self._evaluation_matches_current_paths():
            self._invalidate_evaluation_report()
            return
        if report.get("min_known_rate") != self._evaluation_min_known_rate:
            self._on_evaluation_failed("评测结果与当前 known 匹配率阈值不一致")
            return
        if any(report.get(key) is not False for key in (
            "game_window_connected",
            "input_controller_created",
            "keyboard_mouse_input_sent",
            "model_trained",
            "coverage_counted",
            "dataset_imported",
            "corpus_created",
        )):
            self._on_evaluation_failed("评测结果与只读/未训练安全契约不一致")
            return
        self.evaluation_report = report
        status = str(report.get("status") or "unknown")
        if report.get("real_evaluation_passed") is True:
            self.evaluation_status.setText(
                f"真实评测通过：{status} | 样本 {report.get('real_samples', 0)}"
            )
        elif report.get("real_samples", 0) and report.get("min_known_rate") is None:
            self.evaluation_status.setText(
                f"真实评测已完成（未设通过阈值）：{status} | 真实样本 {report.get('real_samples', 0)}"
            )
        else:
            self.evaluation_status.setText(
                f"真实评测未通过：{status} | 真实样本 {report.get('real_samples', 0)}"
            )
        self.evaluation_detail.setPlainText(json.dumps({
            "status": status,
            "receipts_seen": report.get("receipts_seen"),
            "samples_loaded": report.get("samples_loaded"),
            "real_samples": report.get("real_samples"),
            "fixture_samples": report.get("fixture_samples"),
            "min_known_rate": report.get("min_known_rate"),
            "evaluation_passed": report.get("evaluation_passed"),
            "real_evaluation_passed": report.get("real_evaluation_passed"),
            "summary": report.get("summary"),
            "real_summary": report.get("real_summary"),
            "ood": report.get("ood"),
            "errors": report.get("errors"),
        }, ensure_ascii=False, indent=2))
        self._update_controls()

    def _on_evaluation_failed(self, message: str) -> None:
        if not self._evaluation_matches_current_paths():
            self._invalidate_evaluation_report()
            return
        self.evaluation_report = None
        self.evaluation_status.setText(f"评测失败：{short(message, 360)}")
        self._update_controls()
