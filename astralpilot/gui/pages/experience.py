"""经验页：Q 值表、奖励分量、最近运行。"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPlainTextEdit,
                               QTableWidgetItem, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)
from qfluentwidgets import (BodyLabel, CaptionLabel, CardWidget, ComboBox,
                            ProgressBar, PushButton, SubtitleLabel, TableWidget)

from astralpilot.gui.bridge import BusBridge
from astralpilot.gui.context import GuiContext
from astralpilot.gui.pages import PageBase
from astralpilot.gui.utils import bgr_to_qimage, fmt_ts, imread_unicode, short


class ExperiencePage(PageBase):
    """记忆与学习结果的可视化。数据均为拉取式，点击刷新按需读库。"""

    def __init__(self, ctx: GuiContext, bridge: BusBridge, parent: QWidget | None = None) -> None:
        super().__init__("运行记录", parent)
        self.ctx = ctx
        self.setObjectName("experiencePage")
        self._pending_rows: list[dict[str, Any]] = []
        self._visible_pending_rows: list[dict[str, Any]] = []
        self._detail_image: Any | None = None
        self.last_export_report: dict[str, Any] | None = None
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        row = QHBoxLayout()
        self.btn_refresh = PushButton("刷新", self.body)
        self.btn_refresh.clicked.connect(self.refresh)
        row.addWidget(self.btn_refresh)
        self.btn_export_pending = PushButton("导出标注文件", self.body)
        self.btn_export_pending.clicked.connect(self._export_pending)
        row.addWidget(self.btn_export_pending)
        self.export_hint = CaptionLabel("", self.body)
        row.addWidget(self.export_hint, 1)
        row.addStretch(1)
        self.add_layout(row)

        self.add_widget(SubtitleLabel("待处理标注", self.body))
        filters = QHBoxLayout()
        self.pending_kind_combo = ComboBox(self.body)
        self.pending_kind_combo.addItem("全部来源")
        self.pending_kind_combo.setItemData(0, "all")
        self.pending_kind_combo.addItem("人工")
        self.pending_kind_combo.setItemData(1, "human")
        self.pending_kind_combo.addItem("自动")
        self.pending_kind_combo.setItemData(2, "pseudo")
        self.pending_kind_combo.currentTextChanged.connect(self._render_pending)
        filters.addWidget(self.pending_kind_combo)
        self.pending_screen_combo = ComboBox(self.body)
        self.pending_screen_combo.addItem("全部界面")
        self.pending_screen_combo.currentTextChanged.connect(self._render_pending)
        filters.addWidget(self.pending_screen_combo)
        filters.addStretch(1)
        self.pending_summary = CaptionLabel("", self.body)
        filters.addWidget(self.pending_summary)
        self.add_layout(filters)

        self.pending_table = TableWidget(self.body)
        self.pending_table.setColumnCount(7)
        self.pending_table.setRowCount(0)
        self.pending_table.setHorizontalHeaderLabels(
            ["编号", "来源", "界面", "标签", "可信度", "识别详情", "时间"])
        self.pending_table.verticalHeader().setVisible(False)
        self.pending_table.setEditTriggers(TableWidget.NoEditTriggers)
        self.pending_table.horizontalHeader().setStretchLastSection(True)
        self.pending_table.setMinimumHeight(190)
        self.pending_table.itemSelectionChanged.connect(self._on_pending_selected)
        self.add_widget(self.pending_table)

        detail_card = CardWidget(self.body)
        detail_layout = QHBoxLayout(detail_card)
        detail_layout.setContentsMargins(12, 10, 12, 10)
        self.detail_preview = QLabel(detail_card)
        self.detail_preview.setAlignment(Qt.AlignCenter)
        self.detail_preview.setMinimumSize(420, 236)
        self.detail_preview.setStyleSheet("background:#101014;border-radius:8px;")
        detail_layout.addWidget(self.detail_preview, 3)
        detail_side = QVBoxLayout()
        self.detail_path = CaptionLabel("", detail_card)
        self.detail_path.setWordWrap(True)
        detail_side.addWidget(self.detail_path)
        self.detail_meta = QPlainTextEdit(detail_card)
        self.detail_meta.setReadOnly(True)
        self.detail_meta.setMinimumHeight(200)
        detail_side.addWidget(self.detail_meta, 1)
        detail_layout.addLayout(detail_side, 2)
        self.add_widget(detail_card)
        self._clear_pending_detail()

        # --- Q 值表（按界面分组）--- #
        self.add_widget(SubtitleLabel("操作经验", self.body))
        self.q_tree = QTreeWidget(self.body)
        self.q_tree.setHeaderLabels(["界面 / 动作", "经验值"])
        self.q_tree.setColumnCount(2)
        self.q_tree.setMinimumHeight(260)
        self.add_widget(self.q_tree)

        # --- 奖励分量 --- #
        reward_card = CardWidget(self.body)
        rv = QHBoxLayout(reward_card)
        rv.setContentsMargins(14, 10, 14, 10)
        left = SubtitleLabel("得分构成（本次运行累计）", reward_card)
        rv.addWidget(left)
        self.reward_box = QHBoxLayout()
        rv.addLayout(self.reward_box, 1)
        self._reward_bars: dict[str, tuple[ProgressBar, BodyLabel]] = {}
        self.add_widget(reward_card)

        # --- 最近运行 --- #
        self.add_widget(SubtitleLabel("最近任务", self.body))
        self.runs = TableWidget(self.body)
        self.runs.setColumnCount(6)
        self.runs.setRowCount(0)
        self.runs.setHorizontalHeaderLabels(["运行编号", "任务", "状态", "步数", "得分", "开始时间"])
        self.runs.verticalHeader().setVisible(False)
        self.runs.setEditTriggers(TableWidget.NoEditTriggers)
        self.runs.horizontalHeader().setStretchLastSection(True)
        self.runs.setMinimumHeight(200)
        self.add_widget(self.runs)
        self.finish()

    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        self._refresh_pending()
        self._refresh_q()
        self._refresh_reward()
        self._refresh_runs()

    def _refresh_pending(self) -> None:
        try:
            rows = self.ctx.store.pending_labels(limit=500, kinds=("human", "pseudo"))
        except Exception as e:  # noqa: BLE001
            self._pending_rows = []
            self.pending_table.setRowCount(0)
            self.pending_summary.setText(f"待处理标注读取失败：{type(e).__name__}: {short(e, 100)}")
            return

        self._pending_rows = []
        for row in rows:
            item = dict(row)
            raw_meta = item.get("meta")
            try:
                item["meta"] = json.loads(raw_meta) if raw_meta else {}
            except (TypeError, ValueError) as e:
                item["meta"] = {}
                item["meta_error"] = f"{type(e).__name__}: {e}"
            self._pending_rows.append(item)

        pending_screens = {str(item.get("screen_id") or "unknown") for item in self._pending_rows}
        screens = sorted(pending_screens | set(self.ctx.graph.ids()))
        current = self.pending_screen_combo.currentText()
        self.pending_screen_combo.blockSignals(True)
        self.pending_screen_combo.clear()
        self.pending_screen_combo.addItem("全部界面")
        self.pending_screen_combo.addItems(screens)
        if current in screens:
            self.pending_screen_combo.setCurrentText(current)
        self.pending_screen_combo.blockSignals(False)
        self._render_pending()

    def _render_pending(self) -> None:
        kind = str(self.pending_kind_combo.currentData())
        screen = self.pending_screen_combo.currentText()
        rows = [
            item for item in self._pending_rows
            if (kind == "all" or item.get("kind") == kind)
            and (screen == "全部界面" or str(item.get("screen_id")) == screen)
        ]
        self.pending_summary.setText(
            f"待处理 {len(rows)} 条（共 {len(self._pending_rows)} 条）")
        self._visible_pending_rows = rows
        self.pending_table.blockSignals(True)
        self.pending_table.setRowCount(len(rows))
        self.pending_table.clearSelection()
        for r, item in enumerate(rows):
            evidence = self._pending_evidence(item)
            cells = (
                str(item.get("id", "")),
                {"human": "人工", "pseudo": "自动"}.get(str(item.get("kind", "")), str(item.get("kind", ""))),
                str(item.get("screen_id", "")),
                str(item.get("labels", "")),
                f"{float(item.get('confidence', 0.0) or 0.0):.3f}",
                evidence,
                fmt_ts(item.get("ts")),
            )
            for c, text in enumerate(cells):
                cell = QTableWidgetItem(text)
                cell.setToolTip(short(text, 160))
                self.pending_table.setItem(r, c, cell)
            self.pending_table.item(r, 3).setToolTip(str(item.get("frame_path", "")))
            self.pending_table.item(r, 5).setToolTip(short(evidence, 240))
        self.pending_table.blockSignals(False)
        self._clear_pending_detail()

    def _export_pending(self, out_path: Path | None = None) -> dict[str, Any] | None:
        if out_path is None:
            from astralpilot.core.config import resolve

            out_path = resolve("data/reports") / f"pending_labels_{time.time_ns()}.jsonl"
        kind = str(self.pending_kind_combo.currentData())
        kinds = ("human", "pseudo") if kind == "all" else (kind,)
        screen = self.pending_screen_combo.currentText()
        screen_id = "" if screen == "全部界面" else screen
        try:
            report = self.ctx.store.export_pending_labels_jsonl(
                out_path, kinds=kinds, screen_id=screen_id, limit=500)
        except Exception as e:  # noqa: BLE001
            self.last_export_report = None
            self.export_hint.setText(f"导出失败：{type(e).__name__}: {short(e, 100)}")
            return None
        self.last_export_report = report
        self.export_hint.setText(
            f"已导出 {report['written']} 条 -> {report['out']}；"
            f"缺失 {len(report['missing_frames'])} 条")
        return report

    def _on_pending_selected(self) -> None:
        row = self.pending_table.currentRow()
        if row < 0 or row >= len(self._visible_pending_rows):
            self._clear_pending_detail()
            return
        self._show_pending_detail(self._visible_pending_rows[row])

    def _show_pending_detail(self, item: dict[str, Any]) -> None:
        frame_path = str(item.get("frame_path") or "")
        self.detail_path.setText(f"画面文件：{frame_path}")
        if item.get("meta_error"):
            self.detail_meta.setPlainText(f"证据读取失败：{item['meta_error']}")
        else:
            self.detail_meta.setPlainText(
                json.dumps(item.get("meta") or {}, ensure_ascii=False, indent=2))
        image = imread_unicode(frame_path)
        self._detail_image = image
        if image is None:
            self.detail_preview.setText("图片读取失败或文件不存在")
            return
        self._update_detail_preview()

    def _clear_pending_detail(self) -> None:
        self._detail_image = None
        self.detail_preview.clear()
        self.detail_preview.setText("选择左侧标注以预览")
        self.detail_path.setText("画面文件：—")
        self.detail_meta.setPlainText("选择左侧标注以查看详细信息")

    def _update_detail_preview(self) -> None:
        if self._detail_image is None:
            return
        pixmap = QPixmap.fromImage(bgr_to_qimage(self._detail_image)).scaled(
            self.detail_preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.detail_preview.setPixmap(pixmap)

    def resizeEvent(self, event) -> None:  # noqa: ANN001, N802
        super().resizeEvent(event)
        if getattr(self, "_detail_image", None) is not None and hasattr(self, "detail_preview"):
            self._update_detail_preview()

    @staticmethod
    def _pending_evidence(item: dict[str, Any]) -> str:
        if item.get("meta_error"):
            return f"证据读取失败：{item['meta_error']}"
        rejection = (item.get("meta") or {}).get("rejection")
        if not rejection:
            return "—"
        nn = rejection.get("nn") or {}
        if nn:
            return f"AI 熟悉={nn.get('known')} / 陌生度={nn.get('ood_score')}"
        return "有拒识证据"

    def _refresh_q(self) -> None:
        try:
            table: dict[str, dict[str, float]] = self.ctx.store.q_table()
        except Exception:  # noqa: BLE001
            table = {}
        self.q_tree.clear()
        for sid in sorted(table):
            actions = table[sid]
            top = QTreeWidgetItem([f"{sid}（{len(actions)} 个动作）", ""])
            self.q_tree.addTopLevelItem(top)
            for a, q in sorted(actions.items(), key=lambda kv: -kv[1]):
                top.addChild(QTreeWidgetItem([a, f"{q:+.4f}"]))
            top.setExpanded(True)

    def _refresh_reward(self) -> None:
        engine = self.ctx.engine
        report: dict[str, Any] = engine.reward.report() if engine is not None else {}
        by: dict[str, float] = report.get("by_component") or {}
        for name, (bar, num) in self._reward_bars.items():
            if name in by:
                v = float(by[name])
                bar.setValue(min(100, int(round(abs(v) * 10))))
                num.setText(f"{name}: {v:+.2f}")
        new = [k for k in by if k not in self._reward_bars]
        for name in new:
            holder_body = BodyLabel("", self.body)
            bar = ProgressBar(self.body)
            bar.setRange(0, 100)
            bar.setFixedWidth(90)
            self.reward_box.addWidget(bar)
            self.reward_box.addWidget(holder_body)
            v = float(by[name])
            bar.setValue(min(100, int(round(abs(v) * 10))))
            holder_body.setText(f"{name}: {v:+.2f}")
            self._reward_bars[name] = (bar, holder_body)
        if not by and not self._reward_bars:
            lab = BodyLabel("尚无数据（运行一次任务后查看）", self.body)
            self.reward_box.addWidget(lab)
            self._reward_bars["__empty__"] = (ProgressBar(self.body), lab)
            self._reward_bars["__empty__"][0].setVisible(False)

    def _refresh_runs(self) -> None:
        try:
            stats = self.ctx.store.stats()
        except Exception:  # noqa: BLE001
            stats = {}
        runs = stats.get("recent_runs") or []
        self.runs.setRowCount(len(runs))
        for r, run in enumerate(runs):
            cells = (str(run.get("run_id", "")), str(run.get("task_id", "")),
                     str(run.get("status", "")), str(run.get("steps", "")),
                     f"{float(run.get('reward', 0) or 0):.2f}", fmt_ts(run.get("started")))
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setToolTip(short(text, 120))
                self.runs.setItem(r, c, item)
