"""日志页：Ev.LOG / Ev.ALERT + python logging 桥接。"""

from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtWidgets import QHBoxLayout, QWidget
from qfluentwidgets import BodyLabel, CaptionLabel, PlainTextEdit, PushButton, SwitchButton

from astralpilot.gui.bridge import BusBridge, LogBridge
from astralpilot.gui.context import GuiContext
from astralpilot.gui.pages import PageBase
from astralpilot.gui.utils import fmt_ts, short

LEVEL_COLOR = {"ERROR": "#ff6b6b", "WARNING": "#f5c76a", "ALERT": "#f5c76a",
               "CRITICAL": "#ff4d4d", "INFO": "#d0d0d4", "DEBUG": "#8a8a8e"}
LEVEL_LABELS = {
    "DEBUG": "调试",
    "INFO": "信息",
    "WARNING": "警告",
    "WARN": "警告",
    "ERROR": "错误",
    "CRITICAL": "严重错误",
    "ALERT": "提醒",
}
FILTER_LEVELS = {"WARNING", "WARN", "ERROR", "CRITICAL", "ALERT"}


class LogPage(PageBase):
    """只读日志视图，最多保留 2000 块。"""

    def __init__(self, ctx: GuiContext, bridge: BusBridge, log_bridge: LogBridge,
                 parent: QWidget | None = None) -> None:
        super().__init__("日志", parent)
        self.setObjectName("logPage")
        self._records: list[tuple[str, str, str]] = []
        self.last_export_report: dict[str, Any] | None = None
        self._rendering = False
        self._paused_by_user = False
        row = QHBoxLayout()
        self.btn_clear = PushButton("清空显示", self.body)
        row.addWidget(self.btn_clear)
        row.addWidget(BodyLabel("只看警告和错误", self.body))
        self.warnings_only = SwitchButton(self.body)
        self.warnings_only.setChecked(False)
        self.warnings_only.setOnText("开")
        self.warnings_only.setOffText("关")
        self.warnings_only.checkedChanged.connect(self._render_records)
        row.addWidget(self.warnings_only)
        row.addWidget(BodyLabel("自动滚动", self.body))
        self.auto_follow = SwitchButton(self.body)
        self.auto_follow.setChecked(True)
        self.auto_follow.setOnText("开")
        self.auto_follow.setOffText("关")
        self.auto_follow.checkedChanged.connect(self._on_auto_follow_changed)
        row.addWidget(self.auto_follow)
        self.btn_latest = PushButton("回到最新", self.body)
        self.btn_latest.clicked.connect(self._go_latest)
        row.addWidget(self.btn_latest)
        self.follow_status = CaptionLabel("自动滚动中", self.body)
        row.addWidget(self.follow_status)
        self.count_label = BodyLabel("显示 0 条", self.body)
        row.addWidget(self.count_label)
        row.addStretch(1)
        self.add_layout(row)
        export_row = QHBoxLayout()
        self.btn_export = PushButton("导出日志", self.body)
        self.btn_export.clicked.connect(self._export_current)
        export_row.addWidget(self.btn_export)
        self.export_hint = CaptionLabel("尚未导出", self.body)
        export_row.addWidget(self.export_hint, 1)
        self.add_layout(export_row)
        self.view = PlainTextEdit(self.body)
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(2000)
        self.view.setMinimumHeight(480)
        self.view.verticalScrollBar().valueChanged.connect(self._on_scroll_changed)
        self.add_widget(self.view)
        self._update_follow_status()
        self.finish()
        self.btn_clear.clicked.connect(self._clear)
        bridge.log.connect(self._on_bus_log)
        bridge.alert.connect(self._on_alert)
        log_bridge.message.connect(self._on_logging)

    # ------------------------------------------------------------------ #
    def _append(self, level: str, text: str) -> None:
        normalized = level.upper()
        self._records.append((normalized, text, fmt_ts()))
        if len(self._records) > 2000:
            del self._records[:-2000]
        self._render_records()

    def _should_follow(self) -> bool:
        return self.auto_follow.isChecked() and not self._paused_by_user

    def _update_follow_status(self) -> None:
        if not self.auto_follow.isChecked():
            text = "自动滚动已关闭"
        elif self._paused_by_user:
            text = "已暂停，正在回看"
        else:
            text = "自动滚动中"
        self.follow_status.setText(text)
        self.btn_latest.setEnabled(not self._should_follow())

    def _render_records(self, *_args) -> None:
        scrollbar = self.view.verticalScrollBar()
        follow = self._should_follow()
        previous_value = scrollbar.value()
        self._rendering = True
        try:
            self.view.clear()
            visible = 0
            for level, text, timestamp in self._records:
                if self.warnings_only.isChecked() and level not in FILTER_LEVELS:
                    continue
                color = LEVEL_COLOR.get(level, "#d0d0d4")
                label = LEVEL_LABELS.get(level, _escape(level))
                self.view.appendHtml(
                    f'<span style="color:{color};white-space:pre-wrap;">{timestamp} [{label}] '
                    f"{_escape(short(text, 400))}</span>")
                visible += 1
            self.count_label.setText(f"显示 {visible} 条")
            if follow:
                scrollbar.setValue(scrollbar.maximum())
            else:
                scrollbar.setValue(min(previous_value, scrollbar.maximum()))
        finally:
            self._rendering = False
        self._update_follow_status()

    def _on_scroll_changed(self, value: int) -> None:
        if self._rendering:
            return
        self._paused_by_user = value < self.view.verticalScrollBar().maximum()
        self._update_follow_status()

    def _on_auto_follow_changed(self, *_args) -> None:
        self._paused_by_user = False
        if self.auto_follow.isChecked():
            scrollbar = self.view.verticalScrollBar()
            scrollbar.setValue(scrollbar.maximum())
        self._update_follow_status()

    def _go_latest(self) -> None:
        self.auto_follow.setChecked(True)
        self._paused_by_user = False
        scrollbar = self.view.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())
        self._update_follow_status()

    def _export_current(self) -> None:
        self._export_logs()

    def _export_logs(self, out_path: str | Path | None = None) -> dict[str, Any] | None:
        records = [
            record for record in self._records
            if not self.warnings_only.isChecked() or record[0] in FILTER_LEVELS
        ]
        if not records:
            self.last_export_report = None
            self.export_hint.setText("当前筛选没有日志可导出")
            return None
        if out_path is None:
            from astralpilot.core.config import resolve

            stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            out_path = resolve("data/reports/log_exports") / f"astralpilot_{stamp}.log"
        target = Path(out_path)
        text = "".join(f"{timestamp} [{level}] {message}\n" for level, message, timestamp in records)
        tmp = target.with_name(target.name + ".tmp")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_bytes(text.encode("utf-8"))
            tmp.replace(target)
        except Exception as e:  # noqa: BLE001 - 导出失败必须反馈给用户
            tmp.unlink(missing_ok=True)
            self.last_export_report = None
            self.export_hint.setText(f"导出失败：{type(e).__name__}: {short(e, 100)}")
            return None
        data = target.read_bytes()
        report = {
            "path": str(target),
            "written": len(records),
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "warnings_only": self.warnings_only.isChecked(),
        }
        self.last_export_report = report
        self.export_hint.setText(
            f"已导出 {report['written']} 条 -> {report['path']}｜"
            f"校验={report['sha256'][:16]}"
        )
        return report

    def _clear(self) -> None:
        self._records.clear()
        self._render_records()

    def _on_bus_log(self, data: dict[str, Any]) -> None:
        self._append(str(data.get("level", "INFO")), str(data.get("message", "")))

    def _on_alert(self, data: dict[str, Any]) -> None:
        self._append(str(data.get("level", "warn")).upper(), str(data.get("message", "")))

    def _on_logging(self, level: str, text: str) -> None:
        self._append(level, text)


def _escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
