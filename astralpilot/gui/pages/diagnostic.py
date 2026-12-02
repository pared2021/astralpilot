"""识别诊断页：加载本地截图并显示模板/OCR/UINet/场景融合结果。"""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QCheckBox, QDoubleSpinBox, QFileDialog, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QTableWidgetItem,
                               QVBoxLayout, QWidget)
from qfluentwidgets import (BodyLabel, CaptionLabel, CardWidget, ComboBox,
                            PrimaryPushButton, PushButton, StrongBodyLabel,
                            SubtitleLabel, TableWidget)

from astralpilot.gui.context import TASK_NAMES, GuiContext
from astralpilot.gui.pages import PageBase
from astralpilot.gui.utils import format_vetoes, short
from astralpilot.gui.workers import (GameCaptureWorker, OfflinePerceptionWorker,
                                     RealMapTemplateWorker)


class DiagnosticPage(PageBase):
    """离线图片识别诊断；不连接游戏窗口，不创建输入控制器。"""

    preflight_analysis_done = Signal(dict)
    preflight_analysis_failed = Signal(str)

    def __init__(self, ctx: GuiContext, parent: QWidget | None = None) -> None:
        super().__init__("画面识别", parent)
        self.ctx = ctx
        self.setObjectName("diagnosticPage")
        self.image_path: Path | None = None
        self.worker: OfflinePerceptionWorker | None = None
        self.capture_worker: GameCaptureWorker | None = None
        self.map_worker: RealMapTemplateWorker | None = None
        self.map_positive_images: list[str] = []
        self.map_negative_images: list[str] = []
        self.map_report: dict[str, Any] | None = None
        self.map_result_rows: list[dict[str, Any]] = []
        self.annotated_pixmap: QPixmap | None = None
        self.last_result: dict[str, Any] | None = None
        self._notify_preflight = False
        self._build_ui()
        self.finish()

    def _build_ui(self) -> None:
        control = CardWidget(self.body)
        cv = QVBoxLayout(control)
        cv.setContentsMargins(14, 10, 14, 10)
        row = QHBoxLayout()
        self.btn_choose = PushButton("选择图片", control)
        self.btn_choose.clicked.connect(self._choose_image)
        self.btn_capture_game = PushButton("截取游戏画面", control)
        self.btn_capture_game.clicked.connect(self._capture_game)
        self.btn_analyze = PrimaryPushButton("开始识别", control)
        self.btn_analyze.clicked.connect(self._start)
        self.btn_save_annotated = PushButton("保存识别图", control)
        self.btn_save_annotated.setEnabled(False)
        self.btn_save_annotated.clicked.connect(self._save_annotated)
        self.btn_save_report = PushButton("保存识别报告", control)
        self.btn_save_report.setEnabled(False)
        self.btn_save_report.clicked.connect(self._save_report)
        row.addWidget(self.btn_choose)
        row.addWidget(self.btn_capture_game)
        row.addWidget(self.btn_analyze)
        row.addWidget(self.btn_save_annotated)
        row.addWidget(self.btn_save_report)
        row.addWidget(BodyLabel("识别任务", control))
        self.task_combo = ComboBox(control)
        for task_id, name in TASK_NAMES.items():
            self.task_combo.addItem(name)
            self.task_combo.setItemData(self.task_combo.count() - 1, task_id)
        self.task_combo.setCurrentIndex(self.task_combo.findData("daily"))
        row.addWidget(self.task_combo)
        row.addStretch(1)
        self.status_label = StrongBodyLabel("请选择一张 16:9 图片", control)
        row.addWidget(self.status_label)
        cv.addLayout(row)
        self.path_label = CaptionLabel("尚未选择文件", control)
        self.path_label.setWordWrap(True)
        cv.addWidget(self.path_label)
        self.add_widget(control)

        content = QHBoxLayout()
        preview_card = CardWidget(self.body)
        pv = QVBoxLayout(preview_card)
        self.preview = QLabel(preview_card)
        self.preview.setMinimumSize(640, 360)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet("background:#101014;border-radius:8px;color:#8a8a8e;")
        self.preview.setText("图片预览")
        pv.addWidget(self.preview)
        content.addWidget(preview_card, stretch=3)

        summary_card = CardWidget(self.body)
        sv = QVBoxLayout(summary_card)
        sv.addWidget(SubtitleLabel("识别结果", summary_card))
        self.summary: dict[str, StrongBodyLabel] = {}
        for key, label in (("primary", "当前界面"), ("confidence", "可信度"),
                           ("known", "识别成功"), ("wall_ms", "耗时(ms)")):
            row = QHBoxLayout()
            row.addWidget(BodyLabel(label, summary_card))
            value = StrongBodyLabel("—", summary_card)
            row.addWidget(value, stretch=1)
            self.summary[key] = value
            sv.addLayout(row)
        self.reason_label = CaptionLabel("判断依据：—", summary_card)
        self.reason_label.setWordWrap(True)
        sv.addWidget(self.reason_label)
        self.nn_label = BodyLabel("AI 判断：—", summary_card)
        self.nn_label.setWordWrap(True)
        sv.addWidget(self.nn_label)
        self.candidates_label = BodyLabel("可能结果：—", summary_card)
        self.candidates_label.setWordWrap(True)
        sv.addWidget(self.candidates_label)
        self.sources_label = BodyLabel("判断依据：—", summary_card)
        self.sources_label.setWordWrap(True)
        sv.addWidget(self.sources_label)
        self.veto_label = BodyLabel("否决明细：—", summary_card)
        self.veto_label.setWordWrap(True)
        sv.addWidget(self.veto_label)
        sv.addWidget(SubtitleLabel("操作预览（不会执行）", summary_card))
        self.decision_label = BodyLabel("等待识别…｜不会发送输入", summary_card)
        self.decision_label.setWordWrap(True)
        sv.addWidget(self.decision_label)
        content.addWidget(summary_card, stretch=2)
        self.add_layout(content)

        tables = QHBoxLayout()
        self.templates = TableWidget(self.body)
        self.templates.setColumnCount(3)
        self.templates.setHorizontalHeaderLabels(["图案匹配", "匹配度", "位置"])
        self.templates.verticalHeader().setVisible(False)
        self.templates.setEditTriggers(TableWidget.NoEditTriggers)
        self.templates.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.templates.setMinimumHeight(260)
        tables.addWidget(self.templates, stretch=1)

        self.ocr = TableWidget(self.body)
        self.ocr.setColumnCount(3)
        self.ocr.setHorizontalHeaderLabels(["识别文字", "可信度", "位置"])
        self.ocr.verticalHeader().setVisible(False)
        self.ocr.setEditTriggers(TableWidget.NoEditTriggers)
        self.ocr.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.ocr.setMinimumHeight(260)
        tables.addWidget(self.ocr, stretch=1)
        self.add_layout(tables)

        map_card = CardWidget(self.body)
        mv = QVBoxLayout(map_card)
        mv.addWidget(SubtitleLabel("地图模板验证（不连接游戏）", map_card))
        map_row = QHBoxLayout()
        self.btn_map_positive = PushButton("选择地图正例", map_card)
        self.btn_map_positive.clicked.connect(lambda: self._choose_map_images(True))
        self.btn_map_negative = PushButton("选择非地图负例", map_card)
        self.btn_map_negative.clicked.connect(lambda: self._choose_map_images(False))
        self.btn_map_verify = PrimaryPushButton("验证地图模板", map_card)
        self.btn_map_verify.clicked.connect(self._start_map_verification)
        self.btn_map_save = PushButton("保存验证报告", map_card)
        self.btn_map_save.setEnabled(False)
        self.btn_map_save.clicked.connect(self._save_map_report)
        map_row.addWidget(self.btn_map_positive)
        map_row.addWidget(self.btn_map_negative)
        map_row.addWidget(self.btn_map_verify)
        map_row.addWidget(self.btn_map_save)
        map_row.addStretch(1)
        mv.addLayout(map_row)
        param_row = QHBoxLayout()
        param_row.addWidget(BodyLabel("通过阈值", map_card))
        self.map_threshold = QDoubleSpinBox(map_card)
        self.map_threshold.setRange(0.0, 1.0)
        self.map_threshold.setSingleStep(0.01)
        self.map_threshold.setDecimals(2)
        self.map_threshold.setValue(0.90)
        param_row.addWidget(self.map_threshold)
        param_row.addWidget(BodyLabel("缩放比例（逗号分隔）", map_card))
        self.map_scales = QLineEdit("0.75,1.0,1.25", map_card)
        self.map_scales.setMaximumWidth(220)
        param_row.addWidget(self.map_scales)
        self.map_failed_only = QCheckBox("只看未通过", map_card)
        self.map_failed_only.toggled.connect(self._render_map_results)
        param_row.addWidget(self.map_failed_only)
        param_row.addStretch(1)
        mv.addLayout(param_row)
        self.map_positive_label = CaptionLabel("地图正例：未选择", map_card)
        self.map_positive_label.setWordWrap(True)
        self.map_negative_label = CaptionLabel("非地图负例：未选择（可选）", map_card)
        self.map_negative_label.setWordWrap(True)
        mv.addWidget(self.map_positive_label)
        mv.addWidget(self.map_negative_label)
        self.map_status_label = StrongBodyLabel("请选择至少一张地图正例", map_card)
        mv.addWidget(self.map_status_label)
        self.map_summary_label = BodyLabel("验证汇总：—", map_card)
        self.map_summary_label.setWordWrap(True)
        mv.addWidget(self.map_summary_label)
        self.map_count_label = CaptionLabel("结果：—", map_card)
        mv.addWidget(self.map_count_label)
        self.map_results = TableWidget(map_card)
        self.map_results.setColumnCount(6)
        self.map_results.setHorizontalHeaderLabels(["类型", "文件", "缩放", "匹配度", "结果", "耗时(ms)"])
        self.map_results.verticalHeader().setVisible(False)
        self.map_results.setEditTriggers(TableWidget.NoEditTriggers)
        self.map_results.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.map_results.setMinimumHeight(220)
        mv.addWidget(self.map_results)
        self.map_card = map_card
        self.add_widget(map_card)

    def _choose_map_images(self, positive: bool) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择图片" if positive else "选择非地图图片", "",
            "图片 (*.png *.jpg *.jpeg *.bmp)",
        )
        if not paths:
            return
        if positive:
            self.map_positive_images = list(paths)
            self.map_positive_label.setText(
                f"地图正例：{len(paths)} 张｜{short(paths[0], 90)}"
            )
        else:
            self.map_negative_images = list(paths)
            self.map_negative_label.setText(
                f"非地图负例：{len(paths)} 张｜{short(paths[0], 90)}"
            )

    def _start_map_verification(self) -> None:
        if self.map_worker is not None and self.map_worker.isRunning():
            return
        if not self.map_positive_images:
            self.map_status_label.setText("请先选择至少一张地图正例")
            return
        try:
            from scripts.verify_real_map_template import parse_scales

            scales = parse_scales(self.map_scales.text())
        except ValueError as exc:
            self.map_status_label.setText(f"缩放比例格式错误：{exc}")
            return
        self.btn_map_positive.setEnabled(False)
        self.btn_map_negative.setEnabled(False)
        self.btn_map_verify.setEnabled(False)
        self.btn_map_save.setEnabled(False)
        self.map_report = None
        self.map_result_rows = []
        self.map_results.setRowCount(0)
        self.map_count_label.setText("结果：计算中…")
        self.map_summary_label.setText("验证汇总：计算中…")
        self.map_status_label.setText("地图模板验证中…｜不会连接游戏或发送输入")
        out_dir = Path("data/reports/gui_map_template_checks") / str(time.time_ns())
        self.map_worker = RealMapTemplateWorker(
            self.map_positive_images,
            self.map_negative_images,
            out_dir,
            self,
            min_score=float(self.map_threshold.value()),
            scales=scales,
        )
        self.map_worker.done.connect(self._on_map_done)
        self.map_worker.failed.connect(self._on_map_failed)
        self.map_worker.start()

    def _on_map_failed(self, message: str) -> None:
        self.btn_map_positive.setEnabled(True)
        self.btn_map_negative.setEnabled(True)
        self.btn_map_verify.setEnabled(True)
        self.map_status_label.setText(f"地图模板验证失败：{short(message, 140)}")

    def _on_map_done(self, report: dict[str, Any]) -> None:
        self.btn_map_positive.setEnabled(True)
        self.btn_map_negative.setEnabled(True)
        self.btn_map_verify.setEnabled(True)
        self.btn_map_save.setEnabled(True)
        self.map_report = report
        summary = report.get("summary") or {}
        passed = bool(summary.get("all_passed"))
        self.map_status_label.setText("地图模板验证完成：全部通过" if passed else "地图模板验证完成：存在未通过项")
        self.map_summary_label.setText(
            f"地图正例 {summary.get('positive_passed', 0)}/{summary.get('positive_total', 0)}｜"
            f"非地图负例 {summary.get('negative_passed', 0)}/{summary.get('negative_total', 0)}｜"
            f"最低正例 {float(summary.get('min_positive_score', 0.0)):.6f}｜"
            f"最高负例 {float(summary.get('max_negative_score', 0.0)):.6f}｜"
            f"平均耗时 {float(summary.get('avg_elapsed_ms', 0.0)):.3f}ms"
        )
        self.map_result_rows = list(report.get("results") or [])
        self._render_map_results()

    def _render_map_results(self) -> None:
        rows = [
            row for row in self.map_result_rows
            if not self.map_failed_only.isChecked() or not row.get("passed")
        ]
        failed = sum(not row.get("passed") for row in self.map_result_rows)
        self.map_count_label.setText(
            f"结果：共 {len(self.map_result_rows)} 项｜未通过 {failed} 项｜当前显示 {len(rows)} 项"
        )
        self.map_results.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            values = [
                "地图" if row.get("kind") == "positive" else "非地图",
                short(row.get("path", ""), 90),
                f"{float(row.get('scale', 1.0)):.2f}",
                f"{float(row.get('score', 0.0)):.6f}",
                "通过" if row.get("passed") else "未通过",
                f"{float(row.get('elapsed_ms', 0.0)):.3f}",
            ]
            for column, value in enumerate(values):
                self.map_results.setItem(row_index, column, QTableWidgetItem(value))

    def _save_map_report(self) -> None:
        if self.map_report is None:
            self.map_status_label.setText("没有可保存的地图模板验证报告")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "保存地图模板验证报告", "map_template_report.json", "JSON 报告 (*.json)",
        )
        if not path:
            return
        try:
            Path(path).write_text(
                json.dumps({
                    "schema_version": 1,
                    "exported_at": datetime.now(timezone.utc).isoformat(),
                    "mode": "offline_template_verification",
                    "report": self.map_report,
                }, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except (OSError, TypeError, ValueError) as e:
            self.map_status_label.setText(
                f"地图模板验证报告保存失败：{type(e).__name__}: {short(e, 100)}"
            )
            return
        self.map_status_label.setText(f"地图模板验证报告已保存：{path}")

    def load_image(self, path: str | Path) -> bool:
        if self.worker is not None and self.worker.isRunning():
            self.status_label.setText("识别进行中，请等待完成")
            return False
        self.image_path = Path(path)
        self.annotated_pixmap = None
        self.last_result = None
        self.btn_save_annotated.setEnabled(False)
        self.btn_save_report.setEnabled(False)
        self.decision_label.setText("等待识别…｜不会发送输入")
        self.veto_label.setText("否决明细：—")
        self.path_label.setText(str(self.image_path))
        pixmap = QPixmap(str(self.image_path))
        if pixmap.isNull():
            self.status_label.setText("图片读取失败")
            return False
        self.preview.setPixmap(pixmap.scaled(
            self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation,
        ))
        self.status_label.setText("图片已加载，可以开始识别")
        return True

    def analyze_image(self, path: str | Path, task_id: str = "daily",
                      notify_preflight: bool = False) -> bool:
        if not self.load_image(path):
            return False
        if task_id in TASK_NAMES:
            self.task_combo.setCurrentIndex(self.task_combo.findData(task_id))
        self._notify_preflight = bool(notify_preflight)
        self._start()
        return True

    def _choose_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择图片", "", "图片 (*.png *.jpg *.jpeg *.bmp)",
        )
        if path:
            self.load_image(path)

    def _capture_game(self) -> None:
        if self.capture_worker is not None and self.capture_worker.isRunning():
            return
        self.btn_capture_game.setEnabled(False)
        self.status_label.setText("正在截取游戏画面…")
        self.capture_worker = GameCaptureWorker(self.ctx.cfg, self)
        self.capture_worker.done.connect(self._on_game_captured)
        self.capture_worker.failed.connect(self._on_capture_failed)
        self.capture_worker.start()

    def _on_game_captured(self, path: str) -> None:
        self.btn_capture_game.setEnabled(True)
        if not self.load_image(path):
            return
        self.status_label.setText("游戏画面已保存，开始识别…")
        self._start()

    def _on_capture_failed(self, message: str) -> None:
        self.btn_capture_game.setEnabled(True)
        self.status_label.setText(f"游戏画面获取失败：{short(message, 120)}")

    def _start(self) -> None:
        if self.image_path is None:
            self.status_label.setText("请先选择图片")
            return
        if self.worker is not None and self.worker.isRunning():
            return
        self.btn_analyze.setEnabled(False)
        self.btn_save_annotated.setEnabled(False)
        self.btn_save_report.setEnabled(False)
        self.last_result = None
        self.annotated_pixmap = None
        self.decision_label.setText("等待识别…｜不会发送输入")
        self.status_label.setText("识别中…")
        self.worker = OfflinePerceptionWorker(
            self.ctx.cfg, str(self.image_path), str(self.task_combo.currentData()), self,
        )
        self.worker.done.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()

    def _on_failed(self, message: str) -> None:
        self.btn_analyze.setEnabled(True)
        self.status_label.setText(f"识别失败：{short(message, 120)}")
        if self._notify_preflight:
            self._notify_preflight = False
            self.preflight_analysis_failed.emit(message)

    def _on_done(self, result: dict[str, Any]) -> None:
        self.btn_analyze.setEnabled(True)
        self.status_label.setText("识别完成")
        self.last_result = result
        if self._notify_preflight:
            self._notify_preflight = False
            self.preflight_analysis_done.emit(dict(result))
        self.btn_save_report.setEnabled(True)
        self._draw_annotated(result)
        self.summary["primary"].setText(str(result.get("primary", "—")))
        self.summary["confidence"].setText(f"{float(result.get('confidence', 0.0)):.3f}")
        self.summary["known"].setText("是" if result.get("known") else "否")
        self.summary["wall_ms"].setText(f"{float(result.get('wall_ms', 0.0)):.2f}")
        self.reason_label.setText(f"判断依据：{short(result.get('reason', '—'), 160)}")
        nn = result.get("nn")
        if nn:
            self.nn_label.setText(
                f"AI 判断：可能={short(nn.get('labels'), 80)}｜熟悉={nn.get('known')}｜"
                f"陌生度={nn.get('ood_score')}｜模型={nn.get('model_version')}"
            )
        else:
            self.nn_label.setText("AI 判断：无输出")
        self.candidates_label.setText(f"可能结果：{short(result.get('candidates'), 160)}")
        self.sources_label.setText(f"判断依据：{short(result.get('sources'), 160)}")
        vetoed = result.get("vetoed")
        if not isinstance(vetoed, list):
            state_candidates = result.get("state_candidates")
            vetoed = [
                item for item in state_candidates
                if isinstance(item, dict) and item.get("veto")
            ] if isinstance(state_candidates, list) else []
        self.veto_label.setText(f"否决明细：{format_vetoes(vetoed)}")
        decision = result.get("decision")
        if decision:
            self.decision_label.setText(
                f"操作预览：{TASK_NAMES.get(str(decision.get('task_id')), decision.get('task_id'))}｜{decision.get('subgoal')}\n"
                f"操作：{decision.get('describe')}\n"
                f"依据：{short(decision.get('reason'), 120)}\n"
                "未发送键鼠输入"
            )
        else:
            self.decision_label.setText("未生成操作预览｜不会发送输入")
        self._fill_table(self.templates, result.get("templates") or [],
                         ("template_id", "score", "rect"))
        self._fill_table(self.ocr, result.get("ocr") or [], ("text", "score", "rect"))

    def _draw_annotated(self, result: dict[str, Any]) -> None:
        if self.image_path is None:
            return
        base = QPixmap(str(self.image_path))
        if base.isNull():
            return
        annotated = base.copy()
        painter = QPainter(annotated)
        painter.setPen(QPen(QColor(0, 255, 0), 4))
        for hit in result.get("templates") or []:
            x, y, w, h = hit["rect"]
            painter.drawRect(x, y, w, h)
        painter.setPen(QPen(QColor(255, 190, 0), 2))
        for hit in (result.get("ocr") or [])[:20]:
            x, y, w, h = hit["rect"]
            painter.drawRect(x, y, w, h)
        painter.setPen(QPen(QColor(255, 0, 0), 4))
        painter.drawText(
            24, 42,
            f"{result.get('primary', 'unknown')} 可信度={float(result.get('confidence', 0.0)):.2f}",
        )
        painter.end()
        self.annotated_pixmap = annotated
        self.btn_save_annotated.setEnabled(True)
        self.preview.setPixmap(annotated.scaled(
            self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation,
        ))

    def _save_annotated(self) -> None:
        if self.annotated_pixmap is None:
            self.status_label.setText("没有可保存的识别图")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "保存识别图", "", "PNG 图片 (*.png)",
        )
        if not path:
            return
        if self.annotated_pixmap.save(path, "PNG"):
            self.status_label.setText(f"识别图已保存：{path}")
        else:
            self.status_label.setText("识别图保存失败")

    def _save_report(self) -> None:
        if self.last_result is None or self.image_path is None:
            self.status_label.setText("没有可保存的识别报告")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "保存识别报告", "recognition_report.json", "JSON 报告 (*.json)",
        )
        if not path:
            return
        try:
            report = {
                "schema_version": 1,
                "exported_at": datetime.now(timezone.utc).isoformat(),
                "mode": "offline_dry_run",
                "image": {
                    "path": str(self.image_path),
                    "width": self.last_result.get("width"),
                    "height": self.last_result.get("height"),
                    "sha256": hashlib.sha256(self.image_path.read_bytes()).hexdigest(),
                },
                "result": self.last_result,
            }
            Path(path).write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except (OSError, TypeError, ValueError) as e:
            self.status_label.setText(f"识别报告保存失败：{type(e).__name__}: {short(e, 100)}")
            return
        self.status_label.setText(f"识别报告已保存：{path}")

    @staticmethod
    def _fill_table(table: TableWidget, rows: list[dict[str, Any]],
                    keys: tuple[str, str, str]) -> None:
        table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, key in enumerate(keys):
                value = row.get(key, "")
                if key == "score":
                    text = f"{float(value):.4f}"
                else:
                    text = short(value, 120)
                table.setItem(r, c, QTableWidgetItem(text))
