"""标注队列页：未知界面帧的人工标注。"""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QVBoxLayout, QWidget)
from qfluentwidgets import (BodyLabel, CaptionLabel, CardWidget, ComboBox,
                            ListWidget, PrimaryPushButton, ProgressBar, PushButton,
                            StrongBodyLabel, SubtitleLabel, SwitchButton)

from astralpilot.core.config import resolve
from astralpilot.gui.bridge import BusBridge
from astralpilot.gui.context import GuiContext
from astralpilot.gui.pages import PageBase
from astralpilot.gui.utils import bgr_to_qimage, imread_unicode, short
from astralpilot.gui.workers import ChecklistCaptureWorker, CoverageAuditWorker, RealModePreflightWorker
from scripts import capture_real_checklist, capture_real_frame

FRAME_SOURCE_NAMES = {
    "all": "全部来源",
    "checklist": "清单采集",
    "rejected": "识别拒绝",
    "ordinary": "普通画面",
}
CHECKLIST_SESSION_NAME = "checklist_session.json"


class LabelingPage(PageBase):
    """data/frames/unknown/*.png 的缩略图网格 + 标注表单。"""

    def __init__(self, ctx: GuiContext, bridge: BusBridge, parent: QWidget | None = None) -> None:
        super().__init__("待标注", parent)
        self.ctx = ctx
        self.setObjectName("labelingPage")
        self._current: Path | None = None
        self._saved_frames: set[str] = set()
        self.last_export_report: dict[str, Any] | None = None
        self._checklist_screens: list[dict[str, str]] = []
        self._checklist_index = 0
        self._checklist_results: list[dict[str, Any]] = []
        self._checklist_discarded: list[dict[str, Any]] = []
        self._checklist_queued: set[str] = set()
        self._checklist_active = False
        self._checklist_session_blocked = False
        self.checklist_quarantine_path: Path | None = None
        self.checklist_worker: ChecklistCaptureWorker | None = None
        self.preflight_worker: RealModePreflightWorker | None = None
        self.preflight_report: dict[str, Any] | None = None
        self.last_preflight_audit_report: dict[str, Any] | None = None
        self.last_preflight_audit_path: Path | None = None
        self.coverage_worker: CoverageAuditWorker | None = None
        self.coverage_report: dict[str, Any] | None = None
        self.coverage_history_report: dict[str, Any] | None = None
        self.last_coverage_export_report: dict[str, Any] | None = None
        self._preflight_ok = False
        self.checklist_out_dir = resolve("data/real_frames/checklist")
        self._build_ui()
        self._load_checklist_session()
        self._load_saved_frames()
        self.refresh()

    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        top = QHBoxLayout()
        row = QHBoxLayout()
        self.btn_refresh = PushButton("刷新待标注", self.body)
        self.btn_refresh.clicked.connect(self.refresh)
        row.addWidget(self.btn_refresh)
        row.addWidget(BodyLabel("画面来源", self.body))
        self.source_filter = ComboBox(self.body)
        for source, name in FRAME_SOURCE_NAMES.items():
            self.source_filter.addItem(name)
            self.source_filter.setItemData(self.source_filter.count() - 1, source)
        self.source_filter.setCurrentIndex(self.source_filter.findData("all"))
        self.source_filter.currentIndexChanged.connect(self.refresh)
        row.addWidget(self.source_filter)
        row.addWidget(BodyLabel("隐藏已保存", self.body))
        self.hide_saved = SwitchButton(self.body)
        self.hide_saved.setChecked(False)
        self.hide_saved.setOnText("开")
        self.hide_saved.setOffText("关")
        self.hide_saved.checkedChanged.connect(self.refresh)
        row.addWidget(self.hide_saved)
        self.stats_label = CaptionLabel("", self.body)
        self.stats_label.setWordWrap(True)
        row.addWidget(self.stats_label, 1)
        self.add_layout(row)
        export_row = QHBoxLayout()
        self.btn_export_saved = PushButton("导出已保存标注", self.body)
        self.btn_export_saved.clicked.connect(lambda: self._export_saved())
        self.export_hint = CaptionLabel(
            "按当前画面来源导出已保存人工标注；包含已消费记录，不受“隐藏已保存”开关影响。", self.body,
        )
        self.export_hint.setWordWrap(True)
        export_row.addWidget(self.btn_export_saved)
        export_row.addWidget(self.export_hint, 1)
        self.add_layout(export_row)
        self._build_checklist_card()

        top.setSpacing(12)
        # 左：缩略图网格
        left_card = CardWidget(self.body)
        lv = QVBoxLayout(left_card)
        lv.setContentsMargins(10, 10, 10, 10)
        lv.addWidget(SubtitleLabel("需要确认的画面", left_card))
        self.thumbs = ListWidget(left_card)
        self.thumbs.setViewMode(QListWidget.IconMode)
        self.thumbs.setIconSize(QSize(160, 90))
        self.thumbs.setGridSize(QSize(178, 116))
        self.thumbs.setResizeMode(QListWidget.Adjust)
        self.thumbs.setMovement(QListWidget.Static)
        self.thumbs.setMinimumSize(560, 420)
        self.thumbs.itemClicked.connect(self._on_select)
        lv.addWidget(self.thumbs)
        top.addWidget(left_card, stretch=3)

        # 右：大图 + 表单
        right_card = CardWidget(self.body)
        rv = QVBoxLayout(right_card)
        rv.setContentsMargins(10, 10, 10, 10)
        self.big = QLabelLike(right_card)
        rv.addWidget(self.big, stretch=3)
        self.evidence_label = CaptionLabel("选择左侧画面查看识别详情", right_card)
        self.evidence_label.setWordWrap(True)
        rv.addWidget(self.evidence_label)
        rv.addWidget(BodyLabel("当前界面", right_card))
        self.screen_combo = ComboBox(right_card)
        rv.addWidget(self.screen_combo)
        rv.addWidget(BodyLabel("额外提示（可多选）", right_card))
        self.overlay_list = ListWidget(right_card)
        self.overlay_list.setMaximumHeight(140)
        rv.addWidget(self.overlay_list)
        self.btn_save = PrimaryPushButton("保存标注", right_card)
        self.btn_save.clicked.connect(self._save)
        rv.addWidget(self.btn_save)
        self.save_hint = CaptionLabel("", right_card)
        rv.addWidget(self.save_hint)
        top.addWidget(right_card, stretch=2)

        self.add_layout(top)
        self.finish()

    # ------------------------------------------------------------------ #
    def _build_checklist_card(self) -> None:
        card = CardWidget(self.body)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.addWidget(SubtitleLabel("非战斗画面采集清单", card))
        preflight_report_row = QHBoxLayout()
        self.btn_read_preflight_report = PushButton("刷新只读预检历史", card)
        self.btn_read_preflight_report.clicked.connect(self._read_latest_preflight_report)
        self.checklist_preflight_report_hint = CaptionLabel(
            "尚未读取；仅查看 JSON，不重新捕获或发送输入", card,
        )
        self.checklist_preflight_report_hint.setWordWrap(True)
        preflight_report_row.addWidget(self.btn_read_preflight_report)
        preflight_report_row.addWidget(self.checklist_preflight_report_hint, 1)
        layout.addLayout(preflight_report_row)
        self.preflight_report_history = ListWidget(card)
        self.preflight_report_history.setMaximumHeight(100)
        self.preflight_report_history.itemClicked.connect(self._on_preflight_history_selected)
        layout.addWidget(self.preflight_report_history)
        self.checklist_status = StrongBodyLabel("", card)
        self.checklist_status.setWordWrap(True)
        layout.addWidget(self.checklist_status)
        self.checklist_progress = ProgressBar(card)
        layout.addWidget(self.checklist_progress)
        self.checklist_hint = CaptionLabel(
            "开始后请按提示手动切换游戏画面；程序只截图，不会自动操作游戏。", card,
        )
        self.checklist_hint.setWordWrap(True)
        layout.addWidget(self.checklist_hint)
        preflight_row = QHBoxLayout()
        self.btn_checklist_preflight = PushButton("检查游戏窗口", card)
        self.btn_checklist_preflight.clicked.connect(self._run_checklist_preflight)
        self.checklist_preflight_label = CaptionLabel("尚未检查；检查通过后才能采集", card)
        self.checklist_preflight_label.setWordWrap(True)
        preflight_row.addWidget(self.btn_checklist_preflight)
        preflight_row.addWidget(self.checklist_preflight_label, 1)
        layout.addLayout(preflight_row)
        self.checklist_session_hint = CaptionLabel(
            "采集进度自动保存；重启后需重新检查游戏窗口", card,
        )
        self.checklist_session_hint.setWordWrap(True)
        layout.addWidget(self.checklist_session_hint)
        buttons = QHBoxLayout()
        self.btn_checklist_start = PrimaryPushButton("开始采集", card)
        self.btn_checklist_capture = PushButton("采集当前画面", card)
        self.btn_checklist_skip = PushButton("跳过这一项", card)
        self.btn_checklist_retake = PushButton("画面不对，重新采集", card)
        self.btn_checklist_confirm = PrimaryPushButton("确认这张画面", card)
        self.btn_checklist_stop = PushButton("停止采集", card)
        self.btn_checklist_start.clicked.connect(self._start_checklist)
        self.btn_checklist_capture.clicked.connect(self._capture_checklist_current)
        self.btn_checklist_skip.clicked.connect(self._skip_checklist_current)
        self.btn_checklist_retake.clicked.connect(self._retake_checklist_previous)
        self.btn_checklist_confirm.clicked.connect(self._confirm_checklist_current)
        self.btn_checklist_stop.clicked.connect(self._stop_checklist)
        for button in (self.btn_checklist_start, self.btn_checklist_capture,
                       self.btn_checklist_skip, self.btn_checklist_retake,
                       self.btn_checklist_confirm, self.btn_checklist_stop):
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        enqueue_row = QHBoxLayout()
        self.btn_checklist_enqueue = PrimaryPushButton("加入待标注", card)
        self.btn_checklist_enqueue.clicked.connect(self._enqueue_checklist_results)
        self.checklist_enqueue_hint = CaptionLabel("采集停止后，可将已确认画面加入待标注", card)
        enqueue_row.addWidget(self.btn_checklist_enqueue)
        enqueue_row.addWidget(self.checklist_enqueue_hint, 1)
        layout.addLayout(enqueue_row)
        coverage_row = QHBoxLayout()
        self.btn_checklist_coverage = PushButton("刷新覆盖摘要", card)
        self.btn_checklist_coverage.clicked.connect(self._run_coverage_audit)
        self.btn_checklist_export_coverage = PushButton("导出覆盖摘要", card)
        self.btn_checklist_export_coverage.setEnabled(False)
        self.btn_checklist_export_coverage.clicked.connect(lambda: self._export_coverage_summary())
        self.checklist_coverage_label = CaptionLabel(
            "尚未采集｜真实 0｜夹具 0｜已确认 0｜缺口 6", card,
        )
        self.checklist_coverage_label.setWordWrap(True)
        coverage_row.addWidget(self.btn_checklist_coverage)
        coverage_row.addWidget(self.btn_checklist_export_coverage)
        coverage_row.addWidget(self.checklist_coverage_label, 1)
        layout.addLayout(coverage_row)
        self.checklist_coverage_export_hint = CaptionLabel("审计成功后即可导出 JSON 证据", card)
        self.checklist_coverage_export_hint.setWordWrap(True)
        layout.addWidget(self.checklist_coverage_export_hint)
        layout.addWidget(SubtitleLabel("覆盖摘要导出历史", card))
        self.checklist_coverage_history = ListWidget(card)
        self.checklist_coverage_history.setMaximumHeight(120)
        self.checklist_coverage_history.itemClicked.connect(self._on_coverage_history_selected)
        layout.addWidget(self.checklist_coverage_history)
        self.checklist_coverage_history_hint = CaptionLabel("暂无导出记录", card)
        self.checklist_coverage_history_hint.setWordWrap(True)
        layout.addWidget(self.checklist_coverage_history_hint)
        self._refresh_coverage_history()
        self.checklist_preview = QLabel("尚未采集画面", card)
        self.checklist_preview.setAlignment(Qt.AlignCenter)
        self.checklist_preview.setFixedSize(360, 203)
        self.checklist_preview.setStyleSheet(
            "background:#101014;border:1px solid #3a3a40;border-radius:6px;color:#8a8a8e;"
        )
        self.checklist_preview_path = CaptionLabel("最近采集：—", card)
        self.checklist_preview_path.setWordWrap(True)
        layout.addWidget(self.checklist_preview)
        layout.addWidget(self.checklist_preview_path)
        self.add_widget(card)
        try:
            self._checklist_screens = capture_real_checklist.load_checklist(
                resolve(capture_real_checklist.DEFAULT_CHECKLIST)
            )
        except Exception as exc:  # noqa: BLE001 - 清单文件是外部输入
            self._checklist_screens = []
            self.checklist_hint.setText(f"清单读取失败：{type(exc).__name__}: {short(exc, 100)}")
        self._update_checklist_ui()

    def _refresh_preflight_report_history(self) -> None:
        self.preflight_report_history.clear()
        root = Path(resolve("data/reports"))
        try:
            paths = sorted(
                root.rglob("real_preflight_report.json"),
                key=lambda path: path.stat().st_mtime_ns,
                reverse=True,
            )[:20] if root.is_dir() else []
        except OSError as exc:
            self.checklist_preflight_report_hint.setText(
                f"扫描失败：{type(exc).__name__}: {short(exc, 140)}"
            )
            return
        for path in paths:
            try:
                label = path.relative_to(root).as_posix()
            except ValueError:
                label = str(path)
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, str(path))
            item.setToolTip(str(path))
            self.preflight_report_history.addItem(item)
        if not paths:
            self.checklist_preflight_report_hint.setText("未找到只读预检报告")
        else:
            self.checklist_preflight_report_hint.setText(
                f"共 {len(paths)} 条只读预检记录；点击任意一条回读"
            )

    def _read_latest_preflight_report(self) -> None:
        self.last_preflight_audit_report = None
        self.last_preflight_audit_path = None
        self._refresh_preflight_report_history()
        if self.preflight_report_history.count() == 0:
            return
        self._on_preflight_history_selected(self.preflight_report_history.item(0))

    def _on_preflight_history_selected(self, item: QListWidgetItem) -> None:
        path = Path(item.data(Qt.UserRole))
        self.last_preflight_audit_report = None
        self.last_preflight_audit_path = None
        try:
            data = path.read_bytes()
            report = json.loads(data.decode("utf-8"))
            if not isinstance(report, dict) or report.get("schema_version") != 1:
                raise ValueError("预检报告格式不受支持")
            attempts = report.get("attempts")
            capture_attempts = report.get("capture_attempts")
            if not isinstance(attempts, list) or any(not isinstance(item, dict) for item in attempts):
                raise ValueError("预检报告 attempts 非法")
            if not isinstance(capture_attempts, list) \
                    or any(not isinstance(item, dict) for item in capture_attempts):
                raise ValueError("预检报告 capture_attempts 非法")
            if report.get("input_controller_created") is not False \
                    or report.get("keyboard_mouse_input_sent") is not False:
                raise ValueError("预检报告包含输入操作，不能作为只读证据")
        except (OSError, ValueError, TypeError) as exc:
            self.checklist_preflight_report_hint.setText(
                f"读取失败：{path.name}｜{type(exc).__name__}: {short(exc, 140)}"
            )
            return
        self.last_preflight_audit_report = report
        self.last_preflight_audit_path = path
        lines = [
            f"文件={path.name}",
            f"窗口={'已找到' if report.get('window_found') else '未找到'}｜"
            f"抓帧={'成功' if report.get('capture_succeeded') else '失败'}",
            f"窗口尝试={len(attempts)}｜抓帧尝试={len(capture_attempts)}｜"
            f"总耗时={report.get('elapsed_ms', '—')}ms",
            "输入控制器=未创建｜键鼠输入=未发送",
        ]
        if report.get("error"):
            lines.append(f"错误={report.get('error_type', 'Error')}: {short(str(report['error']), 100)}")
        digest = hashlib.sha256(data).hexdigest()
        lines.append(f"SHA-256={digest}")
        self.checklist_preflight_report_hint.setText("\n".join(lines))
        self.checklist_preflight_report_hint.setToolTip(f"{path}\nSHA-256={digest}")

    def _set_checklist_preview(self, path: str | Path | None, digest: str = "") -> None:
        self.checklist_preview.clear()
        if not path:
            self.checklist_preview.setText("尚未采集画面")
            self.checklist_preview_path.setText("最近采集：—")
            return
        source = Path(path)
        image = imread_unicode(str(source))
        if image is None:
            self.checklist_preview.setText("画面读取失败")
            self.checklist_preview_path.setText(f"最近采集：{source.name}（无法读取）")
            return
        self.checklist_preview.setPixmap(
            QPixmap.fromImage(bgr_to_qimage(image)).scaled(
                self.checklist_preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation,
            )
        )
        checksum = digest[:12] if digest else "—"
        self.checklist_preview_path.setText(f"最近采集：{source.name}｜校验={checksum}")

    def _checklist_worker_running(self) -> bool:
        return self.checklist_worker is not None and self.checklist_worker.isRunning()

    def _preflight_worker_running(self) -> bool:
        return self.preflight_worker is not None and self.preflight_worker.isRunning()

    def _run_checklist_preflight(self) -> None:
        if self._preflight_worker_running() or self._checklist_worker_running():
            return
        if self._pending_checklist_result() is not None and self._preflight_ok:
            return
        self._preflight_ok = False
        self.preflight_report = None
        self.checklist_preflight_label.setText("正在检查游戏窗口与画面比例…")
        self.btn_checklist_preflight.setEnabled(False)
        self.preflight_worker = RealModePreflightWorker(
            self.ctx.cfg, self, out_dir=Path(self.checklist_out_dir) / "preflight",
            wait_seconds=float(self.ctx.cfg.get("game.preflight_wait_seconds", 0.0)),
            interval_seconds=float(self.ctx.cfg.get("game.preflight_interval_seconds", 0.5)),
            capture_attempt_limit=int(self.ctx.cfg.get("game.preflight_capture_attempts", 1)),
        )
        self.preflight_worker.done.connect(self._on_checklist_preflight_done)
        self.preflight_worker.failed.connect(self._on_checklist_preflight_failed)
        self.preflight_worker.start()
        self._update_checklist_ui()

    def _on_checklist_preflight_done(self, report: dict[str, Any]) -> None:
        pixmap = QPixmap(str(report.get("path", "")))
        if pixmap.isNull():
            self._on_checklist_preflight_failed("ValueError: 检查画面无法读取")
            return
        self.preflight_report = dict(report)
        self._preflight_ok = True
        self.btn_checklist_preflight.setEnabled(True)
        self.checklist_preview.setPixmap(pixmap.scaled(
            self.checklist_preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation,
        ))
        self.checklist_preview_path.setText(
            f"检查画面：{Path(str(report.get('path', ''))).name}｜"
            f"校验={str(report.get('sha256', ''))[:12]}"
        )
        self.checklist_preflight_label.setText(
            f"检查通过：{report.get('title', '')}｜{report.get('width')}x{report.get('height')}｜"
            f"{float(report.get('elapsed_ms', 0.0)):.2f}ms｜未发送输入"
        )
        pending = self._pending_checklist_result()
        if pending is not None:
            self._set_checklist_preview(pending.get("path", ""), str(pending.get("sha256", "")))
        self._update_checklist_ui()

    def _on_checklist_preflight_failed(self, message: str) -> None:
        self._preflight_ok = False
        self.preflight_report = None
        self.btn_checklist_preflight.setEnabled(True)
        pending = self._pending_checklist_result()
        if pending is not None:
            self._set_checklist_preview(pending.get("path", ""), str(pending.get("sha256", "")))
        else:
            self.checklist_preview.clear()
            self.checklist_preview.setText("尚未采集画面")
            self.checklist_preview_path.setText("最近采集：—")
        self.checklist_preflight_label.setText(f"检查失败：{short(message, 140)}")
        self._update_checklist_ui()

    def _current_checklist_screen(self) -> dict[str, str] | None:
        if 0 <= self._checklist_index < len(self._checklist_screens):
            return self._checklist_screens[self._checklist_index]
        return None

    def _checklist_session_path(self) -> Path:
        return Path(self.checklist_out_dir) / CHECKLIST_SESSION_NAME

    def _save_checklist_session(self) -> bool:
        report = {
            "schema_version": 1,
            "active": self._checklist_active,
            "out_dir": str(Path(self.checklist_out_dir).resolve()),
            "index": self._checklist_index,
            "results": list(self._checklist_results),
            "discarded": list(self._checklist_discarded),
            "queued": sorted(self._checklist_queued),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
        }
        try:
            capture_real_checklist.write_report(self._checklist_session_path(), report)
        except OSError as exc:
            self.checklist_session_hint.setText(
                f"进度保存失败：{type(exc).__name__}: {short(exc, 140)}"
            )
            return False
        if self._checklist_active:
            self.checklist_session_hint.setText(
                f"进度已保存：当前 {self._checklist_index + 1}/{len(self._checklist_screens)} 项"
            )
        else:
            self.checklist_session_hint.setText("会话进度已保存：本次清单已结束")
        return True

    def _quarantine_checklist_session(self, path: Path, error: Exception) -> Path | None:
        target = path.with_name(f"{path.stem}.corrupt-{time.time_ns()}{path.suffix}")
        try:
            path.replace(target)
        except OSError as exc:
            self._checklist_session_blocked = True
            self.checklist_session_hint.setText(
                f"进度读取失败：{type(error).__name__}: {short(error, 110)}；"
                f"隔离失败：{type(exc).__name__}: {short(exc, 80)}；已禁止新建会话以防覆盖"
            )
            self._update_checklist_ui()
            return None
        self._checklist_session_blocked = False
        self.checklist_quarantine_path = target
        self.checklist_session_hint.setText(
            f"进度读取失败：{type(error).__name__}: {short(error, 110)}；"
            f"原文件已隔离为 {target.name}；请重新检查后点击开始采集新建会话"
        )
        self._update_checklist_ui()
        return target

    def _load_checklist_session(self) -> None:
        path = self._checklist_session_path()
        if not path.is_file():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("schema_version") != 1:
                raise ValueError("会话文件格式不受支持")
            if data.get("active") is not True:
                self.checklist_session_hint.setText("上次会话已结束；点击开始采集可新建会话")
                return
            if str(Path(str(data.get("out_dir", ""))).resolve()) != str(Path(self.checklist_out_dir).resolve()):
                raise ValueError("会话采集目录不匹配")
            index = data.get("index")
            if isinstance(index, bool) or not isinstance(index, int):
                raise ValueError("会话 index 非法")
            if not 0 <= index < len(self._checklist_screens):
                raise ValueError("会话 index 超出清单范围")
            results = data.get("results")
            discarded = data.get("discarded")
            queued = data.get("queued")
            if not isinstance(results, list) or any(not isinstance(item, dict) for item in results):
                raise ValueError("会话 results 非法")
            if not isinstance(discarded, list) or any(not isinstance(item, dict) for item in discarded):
                raise ValueError("会话 discarded 非法")
            if not isinstance(queued, list) or any(not isinstance(item, str) for item in queued):
                raise ValueError("会话 queued 非法")
            labels = {screen["label"] for screen in self._checklist_screens}
            advanced = 0
            for item in results:
                if item.get("label") not in labels or item.get("status") not in (
                    "captured", "duplicate", "skipped", "error",
                ):
                    raise ValueError("会话结果标签或状态非法")
                if item.get("status") in ("captured", "duplicate"):
                    if not isinstance(item.get("confirmed"), bool):
                        raise ValueError("会话采集结果缺少确认状态")
                    advanced += int(item["confirmed"])
                elif item.get("status") == "skipped":
                    advanced += 1
            if advanced != index:
                raise ValueError("会话 index 与确认/跳过进度不一致")
            for item in results:
                if item.get("status") in ("captured", "duplicate"):
                    capture_real_frame.verify_capture_file(
                        item.get("path", ""),
                        str(item.get("sha256", "")),
                        root=self.checklist_out_dir,
                        description=f"{item.get('label')} 采集画面",
                    )
            for item in discarded:
                if item.get("label") not in labels:
                    raise ValueError("会话 discarded 标签非法")
                action = item.get("action")
                if action in ("moved_to_discarded", "integrity_failed_discarded"):
                    if action == "integrity_failed_discarded" and item.get("missing") is True:
                        if item.get("discarded_path"):
                            raise ValueError("会话缺失作废记录不应包含 discarded_path")
                    else:
                        capture_real_frame.verify_capture_file(
                            item.get("discarded_path", ""),
                            str(item.get("sha256", "")),
                            root=self.checklist_out_dir,
                            description=f"{item.get('label')} 作废画面",
                        )
                elif action == "duplicate_result_removed":
                    capture_real_frame.verify_capture_file(
                        item.get("path", ""),
                        item.get("sha256") or None,
                        root=self.checklist_out_dir,
                        description=f"{item.get('label')} 去重画面",
                    )
                else:
                    raise ValueError("会话 discarded action 非法")
        except (OSError, ValueError, TypeError) as exc:
            self._quarantine_checklist_session(path, exc)
            return

        self._checklist_active = True
        self._checklist_index = index
        self._checklist_results = list(results)
        self._checklist_discarded = list(discarded)
        self._checklist_queued = set(queued)
        self._preflight_ok = False
        self.preflight_report = None
        preview = next(
            (item for item in reversed(self._checklist_results) if item.get("path")),
            None,
        )
        if preview is not None:
            self._set_checklist_preview(preview.get("path", ""), str(preview.get("sha256", "")))
        else:
            self._set_checklist_preview(None)
        self.checklist_session_hint.setText(
            f"已恢复进度：当前 {index + 1}/{len(self._checklist_screens)} 项；请重新检查游戏窗口"
        )
        self._update_checklist_ui()

    def _coverage_worker_running(self) -> bool:
        return self.coverage_worker is not None and self.coverage_worker.isRunning()

    def _run_coverage_audit(self) -> None:
        if self._coverage_worker_running():
            return
        if self._checklist_active:
            self.checklist_coverage_label.setText("清单采集进行中，停止后可刷新覆盖摘要")
            return
        self.coverage_report = None
        self.last_coverage_export_report = None
        self.checklist_coverage_export_hint.setText("审计完成后可导出当前 JSON 证据")
        corpus = Path(self.checklist_out_dir)
        if not (corpus / capture_real_frame.MANIFEST_NAME).is_file():
            self.coverage_report = None
            self.btn_checklist_coverage.setEnabled(True)
            self.btn_checklist_export_coverage.setEnabled(False)
            self.checklist_coverage_label.setText("尚未采集｜真实 0｜夹具 0｜已确认 0｜缺口 6")
            return
        report_path = corpus / "checklist_report.json"
        self.btn_checklist_coverage.setEnabled(False)
        self.btn_checklist_export_coverage.setEnabled(False)
        self.checklist_coverage_label.setText("正在审计六个目标的真实语料覆盖…")
        self.coverage_worker = CoverageAuditWorker(
            corpus,
            resolve(capture_real_checklist.DEFAULT_CHECKLIST),
            report_path if report_path.is_file() else None,
            self,
        )
        self.coverage_worker.done.connect(self._on_coverage_done)
        self.coverage_worker.failed.connect(self._on_coverage_failed)
        self.coverage_worker.start()

    @staticmethod
    def _coverage_summary_lines(report: dict[str, Any]) -> list[str]:
        lines = [
            f"真实覆盖 {report.get('targets_covered', 0)}/{report.get('targets_total', 0)}｜"
            f"夹具 {report.get('fixture_unique_frames', 0)}｜"
            f"已确认 {report.get('confirmed_gui_unique_frames', 0)}｜"
            f"错误 {report.get('error_count', 0)}"
        ]
        for target in report.get("targets", []):
            lines.append(
                f"{target.get('note') or target.get('label')}："
                f"真实 {target.get('real_unique_frames', 0)}｜"
                f"夹具 {target.get('fixture_unique_frames', 0)}｜"
                f"已确认 {target.get('confirmed_gui_frames', 0)}｜"
                f"缺口 {target.get('missing', 0)}"
            )
        return lines

    def _on_coverage_done(self, report: dict[str, Any]) -> None:
        if self.sender() is not self.coverage_worker:
            return
        self.coverage_report = dict(report)
        self.last_coverage_export_report = None
        self.btn_checklist_coverage.setEnabled(True)
        self.btn_checklist_export_coverage.setEnabled(not self._checklist_active)
        self.checklist_coverage_label.setText("\n".join(self._coverage_summary_lines(report)))

    def _on_coverage_failed(self, message: str) -> None:
        if self.sender() is not self.coverage_worker:
            return
        self.coverage_report = None
        self.last_coverage_export_report = None
        self.btn_checklist_coverage.setEnabled(True)
        self.btn_checklist_export_coverage.setEnabled(False)
        self.checklist_coverage_label.setText(f"覆盖审计失败：{short(message, 160)}")

    def _export_coverage_summary(self, out_path: Path | None = None) -> dict[str, Any] | None:
        if self._checklist_active or self._coverage_worker_running():
            self.checklist_coverage_export_hint.setText("请等待采集和覆盖审计完成后再导出")
            return None
        if self.coverage_report is None:
            self.checklist_coverage_export_hint.setText("请先刷新覆盖摘要，再导出 JSON 证据")
            return None
        output = Path(out_path).resolve() if out_path else (
            (Path(self.checklist_out_dir) / f"coverage_summary_{time.time_ns()}.json").resolve()
        )
        try:
            capture_real_checklist.write_report(output, self.coverage_report)
            data = output.read_bytes()
        except OSError as exc:
            self.last_coverage_export_report = None
            self.checklist_coverage_export_hint.setText(
                f"导出失败：{type(exc).__name__}: {short(exc, 140)}"
            )
            return None
        report = {
            "out": str(output),
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "targets_total": int(self.coverage_report.get("targets_total", 0)),
            "targets_covered": int(self.coverage_report.get("targets_covered", 0)),
        }
        self.last_coverage_export_report = report
        self.checklist_coverage_export_hint.setText(
            f"已导出 {report['targets_covered']}/{report['targets_total']} 个目标｜"
            f"{report['bytes']} 字节｜SHA-256={report['sha256'][:12]}…"
        )
        self.checklist_coverage_export_hint.setToolTip(
            f"{report['out']}\nSHA-256={report['sha256']}"
        )
        self._refresh_coverage_history()
        return report

    def _refresh_coverage_history(self) -> None:
        self.checklist_coverage_history.clear()
        self.coverage_history_report = None
        self.checklist_coverage_history_hint.setText("暂无导出记录")
        directory = Path(self.checklist_out_dir)
        paths = sorted(directory.glob("coverage_summary_*.json"), reverse=True) if directory.is_dir() else []
        for path in paths:
            try:
                data = path.read_bytes()
                report = json.loads(data.decode("utf-8"))
                if not isinstance(report, dict) or report.get("schema_version") != 1:
                    raise ValueError("JSON 格式不受支持")
                if not isinstance(report.get("targets"), list):
                    raise ValueError("JSON 缺少 targets")
                if any(not isinstance(target, dict) for target in report["targets"]):
                    raise ValueError("JSON targets 元素必须是对象")
                summary = (
                    f"{path.name}｜{report.get('targets_covered', 0)}/{report.get('targets_total', 0)}｜"
                    f"{len(data)} 字节｜SHA-256={hashlib.sha256(data).hexdigest()[:12]}…"
                )
            except (OSError, ValueError, TypeError) as exc:
                summary = f"{path.name}｜读取失败：{type(exc).__name__}"
            item = QListWidgetItem(summary)
            item.setData(Qt.UserRole, str(path))
            item.setToolTip(str(path))
            self.checklist_coverage_history.addItem(item)
        if paths:
            self.checklist_coverage_history_hint.setText(
                f"共 {len(paths)} 条导出记录；点击任意一条回读摘要和 SHA-256"
            )

    def _on_coverage_history_selected(self, item: QListWidgetItem) -> None:
        path = Path(item.data(Qt.UserRole))
        try:
            data = path.read_bytes()
            report = json.loads(data.decode("utf-8"))
            if not isinstance(report, dict) or report.get("schema_version") != 1:
                raise ValueError("JSON 格式不受支持")
            if not isinstance(report.get("targets"), list):
                raise ValueError("JSON 缺少 targets")
            if any(not isinstance(target, dict) for target in report["targets"]):
                raise ValueError("JSON targets 元素必须是对象")
        except (OSError, ValueError, TypeError) as exc:
            self.coverage_history_report = None
            self.checklist_coverage_history_hint.setText(
                f"读取失败：{path.name}｜{type(exc).__name__}: {short(exc, 140)}"
            )
            return
        self.coverage_history_report = report
        digest = hashlib.sha256(data).hexdigest()
        self.checklist_coverage_history_hint.setText(
            "\n".join(self._coverage_summary_lines(report))
            + f"\n文件={path.name}\nSHA-256={digest}"
        )
        self.checklist_coverage_history_hint.setToolTip(f"{path}\nSHA-256={digest}")

    def _pending_checklist_result(self) -> dict[str, Any] | None:
        current = self._current_checklist_screen()
        if not self._checklist_active or current is None or self._checklist_worker_running():
            return None
        if not self._checklist_results:
            return None
        result = self._checklist_results[-1]
        if (
            result.get("label") == current["label"]
            and result.get("status") in ("captured", "duplicate")
            and not result.get("confirmed", False)
        ):
            return result
        return None

    def _update_checklist_ui(self) -> None:
        total = len(self._checklist_screens)
        self.checklist_progress.setRange(0, max(1, total))
        self.checklist_progress.setValue(self._checklist_index)
        running = self._checklist_worker_running() or self._preflight_worker_running()
        current = self._current_checklist_screen()
        if self._preflight_worker_running():
            text = "正在检查游戏窗口与画面比例…"
        elif not self._checklist_active:
            text = f"未开始｜共 {total} 项" + ("" if self._preflight_ok else "｜请先检查游戏窗口")
        elif running and current is not None:
            text = f"正在采集 {self._checklist_index + 1}/{total}：{current['note'] or current['label']}"
        elif current is not None:
            text = f"当前 {self._checklist_index + 1}/{total}：{current['note'] or current['label']}（请手动切换画面）"
        else:
            text = f"已完成 {self._checklist_index}/{total} 项"
        self.checklist_status.setText(text)
        pending_result = self._pending_checklist_result()
        can_capture = (
            self._checklist_active and not running and current is not None
            and self._preflight_ok and not pending_result
        )
        can_navigate = self._checklist_active and not running and current is not None and not pending_result
        self.btn_checklist_preflight.setEnabled(
            not running and (pending_result is None or not self._preflight_ok)
        )
        self.btn_checklist_export_coverage.setEnabled(
            self.coverage_report is not None
            and not self._checklist_active
            and not self._coverage_worker_running()
        )
        self.btn_checklist_start.setEnabled(
            not self._checklist_active and not self._checklist_session_blocked
            and total > 0 and not running and self._preflight_ok
        )
        self.btn_checklist_capture.setEnabled(can_capture)
        self.btn_checklist_skip.setEnabled(can_navigate)
        self.btn_checklist_retake.setEnabled(pending_result is not None)
        self.btn_checklist_confirm.setEnabled(
            pending_result is not None and self._preflight_ok
            and not pending_result.get("integrity_error")
        )
        self.btn_checklist_stop.setEnabled(self._checklist_active and not running)
        if pending_result:
            if pending_result.get("integrity_error"):
                self.checklist_status.setText(
                    f"画面完整性校验失败：{pending_result['integrity_error']}（请重新采集）"
                )
            else:
                self.checklist_status.setText(
                    f"已采集 {self._checklist_index + 1}/{total}：{current['note'] or current['label']}"
                    "（请确认画面，或重新采集）"
                )
        pending_captures = [
            item for item in self._checklist_results
            if item.get("status") == "captured" and item.get("confirmed", False)
            and item.get("sha256") not in self._checklist_queued
        ]
        self.btn_checklist_enqueue.setEnabled(not self._checklist_active and not running and bool(pending_captures))
        self.checklist_enqueue_hint.setText(
            f"还有 {len(pending_captures)} 张已确认画面可加入待标注" if pending_captures
            else "采集停止后，可将已确认画面加入待标注"
        )

    def _start_checklist(self) -> None:
        if self._checklist_session_blocked:
            self.checklist_session_hint.setText("损坏会话尚未隔离，已禁止新建会话以防覆盖")
            return
        if not self._checklist_screens or self._checklist_worker_running():
            return
        if self._coverage_worker_running():
            self.checklist_coverage_label.setText("覆盖摘要审计进行中，请等待完成后再开始采集")
            return
        if not self._preflight_ok:
            self.checklist_preflight_label.setText("请先检查游戏窗口，检查通过后才能采集")
            return
        self.coverage_report = None
        self.last_coverage_export_report = None
        self.checklist_coverage_label.setText("新清单采集进行中，停止后自动刷新覆盖摘要")
        self.checklist_coverage_export_hint.setText("采集完成后可导出当前 JSON 证据")
        self._checklist_index = 0
        self._checklist_results = []
        self._checklist_discarded = []
        self._checklist_queued = set()
        self._checklist_active = True
        self._set_checklist_preview(None)
        self._save_checklist_session()
        self._update_checklist_ui()

    def _capture_checklist_current(self) -> None:
        current = self._current_checklist_screen()
        if not self._checklist_active or current is None or self._checklist_worker_running():
            return
        if self._pending_checklist_result() is not None:
            return
        if not self._preflight_ok:
            self.checklist_preflight_label.setText("采集前检查已失效，请重新检查游戏窗口")
            return
        self.checklist_worker = ChecklistCaptureWorker(
            self.checklist_out_dir, current["label"], current["note"], self,
        )
        self.checklist_worker.done.connect(self._on_checklist_done)
        self.checklist_worker.failed.connect(self._on_checklist_failed)
        self.checklist_worker.start()
        self._update_checklist_ui()

    def _on_checklist_done(self, report: dict[str, Any]) -> None:
        current = self._current_checklist_screen()
        self.checklist_worker = None
        if current is None:
            return
        self._checklist_results.append({
            "label": current["label"],
            "note": current["note"],
            "status": "duplicate" if report.get("duplicate") else "captured",
            "path": report.get("path", ""),
            "sha256": report.get("sha256", ""),
            "source_kind": report.get("source_kind", ""),
            "manifest_label": report.get("label", ""),
            "confirmed": False,
        })
        self._set_checklist_preview(report.get("path", ""), str(report.get("sha256", "")))
        self._save_checklist_session()
        self._update_checklist_ui()

    def _confirm_checklist_current(self) -> None:
        result = self._pending_checklist_result()
        if result is None or not self._preflight_ok:
            return
        try:
            capture_real_frame.verify_capture_file(
                result.get("path", ""),
                str(result.get("sha256", "")),
                root=self.checklist_out_dir,
                description=f"{result.get('label')} 待确认画面",
            )
        except (OSError, ValueError, TypeError) as exc:
            result["integrity_error"] = f"{type(exc).__name__}: {short(exc, 140)}"
            self._save_checklist_session()
            self.checklist_session_hint.setText("确认前完整性校验失败；请重新采集")
            self.checklist_status.setText(
                f"画面完整性校验失败：{result['integrity_error']}（请重新采集）"
            )
            self._update_checklist_ui()
            return
        result.pop("integrity_error", None)
        result["confirmed"] = True
        result["confirmed_at"] = datetime.now(timezone.utc).isoformat()
        self._checklist_index += 1
        if self._checklist_index >= len(self._checklist_screens):
            self._finish_checklist("清单采集已完成")
        else:
            self._save_checklist_session()
            self._update_checklist_ui()

    def _on_checklist_failed(self, message: str) -> None:
        current = self._current_checklist_screen()
        self.checklist_worker = None
        self._preflight_ok = False
        self.preflight_report = None
        if current is not None:
            self._checklist_results.append({
                "label": current["label"], "note": current["note"],
                "status": "error", "error": message,
            })
        self._save_checklist_session()
        self._update_checklist_ui()
        self.checklist_preflight_label.setText("采集失败，请重新检查游戏窗口后再试")
        self.checklist_status.setText(f"采集失败：{message}（重新检查后可重试，也可跳过）")

    def _skip_checklist_current(self) -> None:
        current = self._current_checklist_screen()
        if not self._checklist_active or current is None or self._checklist_worker_running():
            return
        if self._pending_checklist_result() is not None:
            return
        self._checklist_results.append({
            "label": current["label"], "note": current["note"], "status": "skipped",
        })
        self._checklist_index += 1
        if self._checklist_index >= len(self._checklist_screens):
            self._finish_checklist("清单采集已结束")
        else:
            self._save_checklist_session()
            self._update_checklist_ui()

    def _retake_checklist_previous(self) -> None:
        previous = self._pending_checklist_result()
        if previous is None:
            return
        integrity_failed = bool(previous.get("integrity_error"))
        if integrity_failed or previous.get("status") == "captured":
            try:
                discarded = capture_real_frame.discard_capture(
                    previous.get("path", ""),
                    str(previous.get("sha256", "")),
                    Path(self.checklist_out_dir) / capture_real_frame.MANIFEST_NAME,
                    allow_integrity_failure=integrity_failed,
                )
            except Exception as exc:  # noqa: BLE001 - 作废失败不能回退清单
                self.checklist_status.setText(f"重采准备失败：{type(exc).__name__}: {short(exc, 100)}")
                return
            self._checklist_discarded.append({
                "label": previous.get("label"),
                "action": "integrity_failed_discarded" if integrity_failed else "moved_to_discarded",
                "error": previous.get("integrity_error", ""),
                **discarded,
            })
        else:
            self._checklist_discarded.append({
                "label": previous.get("label"), "action": "duplicate_result_removed",
                "path": previous.get("path", ""),
                "sha256": previous.get("sha256", ""),
            })
        self._checklist_results.pop()
        self._set_checklist_preview(None)
        self._save_checklist_session()
        self._update_checklist_ui()

    def _stop_checklist(self) -> None:
        if self._checklist_active and not self._checklist_worker_running():
            self._finish_checklist("清单采集已停止")

    def _finish_checklist(self, message: str) -> None:
        self._checklist_active = False
        preflight = dict(self.preflight_report) if self.preflight_report else None
        report = {
            "schema_version": 1,
            "total": len(self._checklist_screens),
            "captured": sum(item["status"] == "captured" for item in self._checklist_results),
            "duplicates": sum(item["status"] == "duplicate" for item in self._checklist_results),
            "skipped": sum(item["status"] == "skipped" for item in self._checklist_results),
            "errors": sum(item["status"] == "error" for item in self._checklist_results),
            "confirmed": sum(bool(item.get("confirmed")) for item in self._checklist_results),
            "unconfirmed": sum(
                item.get("status") in ("captured", "duplicate") and not item.get("confirmed", False)
                for item in self._checklist_results
            ),
            "results": list(self._checklist_results),
            "discarded": list(self._checklist_discarded),
            "preflight_checked": preflight is not None,
            "preflight": preflight,
            "game_window_connected": any(
                item.get("source_kind") == "window_capture" for item in self._checklist_results
            ),
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
            "finished_at": datetime.now(timezone.utc).isoformat(),
        }
        self._preflight_ok = False
        self.preflight_report = None
        self.checklist_preflight_label.setText("本次检查已使用，下次采集需重新检查")
        self._save_checklist_session()
        self._update_checklist_ui()
        path = Path(self.checklist_out_dir) / "checklist_report.json"
        try:
            capture_real_checklist.write_report(path, report)
            self.checklist_status.setText(f"{message}｜报告={path}")
            self._run_coverage_audit()
        except OSError as exc:
            self.checklist_status.setText(f"{message}｜报告保存失败：{exc}")

    def _enqueue_checklist_results(self) -> None:
        if self._checklist_active or self._checklist_worker_running():
            return
        candidates = [
            item for item in self._checklist_results
            if item.get("status") == "captured" and item.get("confirmed", False)
            and item.get("sha256") not in self._checklist_queued
        ]
        if not candidates:
            self.checklist_enqueue_hint.setText("没有可加入的已采集画面")
            return
        validated = []
        try:
            for item in candidates:
                source, data = capture_real_frame.read_verified_capture(
                    item.get("path", ""),
                    str(item.get("sha256", "")),
                    root=self.checklist_out_dir,
                    description=f"{item.get('label')} 待入队画面",
                )
                validated.append((item, source, data))
        except (OSError, ValueError, TypeError) as exc:
            self._update_checklist_ui()
            self.checklist_enqueue_hint.setText(
                f"入队前完整性校验失败：{type(exc).__name__}: {short(exc, 110)}；未加入任何画面"
            )
            return
        from astralpilot.memory.experience import LabelRecord

        queue_dir = self.ctx.unknown_frames_dir()
        queue_dir.mkdir(parents=True, exist_ok=True)
        completed = 0
        current_target = None
        current_sidecar = None
        target_backup = None
        sidecar_backup = None
        current_registered = False
        try:
            for item, source, data in validated:
                digest = str(item.get("sha256", ""))
                current_target = queue_dir / f"checklist_{digest[:16]}.png"
                current_sidecar = current_target.with_suffix(".json")
                target_backup = current_target.read_bytes() if current_target.is_file() else None
                sidecar_backup = current_sidecar.read_bytes() if current_sidecar.is_file() else None
                current_registered = False
                capture_real_frame.atomic_write_bytes(current_target, data)
                label = str(item.get("label", ""))
                sidecar = {
                    "queued_at": datetime.now(timezone.utc).isoformat(),
                    "origin": "checklist_capture",
                    "source_frame": str(source),
                    "source_sha256": digest,
                    "source_kind": item.get("source_kind", ""),
                    "checklist_report": str(Path(self.checklist_out_dir) / "checklist_report.json"),
                    "primary": label,
                    "candidate_labels": [label],
                    "confidence": 1.0,
                    "known": False,
                    "nn": {},
                    "model": {},
                    "gate": "清单采集，等待人工确认",
                    "note": item.get("note", ""),
                }
                capture_real_frame.atomic_write_bytes(
                    current_sidecar,
                    (json.dumps(sidecar, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
                )
                self.ctx.store.add_label(LabelRecord(
                    frame_path=str(current_target), screen_id=label, labels=label,
                    kind="rejected", teacher="checklist_capture", confidence=1.0, meta=sidecar,
                ))
                current_registered = True
                self._checklist_queued.add(digest)
                completed += 1
        except Exception as exc:  # noqa: BLE001 - 已成功项保留，当前项回滚
            rollback_error = None
            if current_target is not None and not current_registered:
                try:
                    if target_backup is None:
                        current_target.unlink(missing_ok=True)
                    else:
                        capture_real_frame.atomic_write_bytes(current_target, target_backup)
                    if sidecar_backup is None:
                        current_sidecar.unlink(missing_ok=True)
                    else:
                        capture_real_frame.atomic_write_bytes(current_sidecar, sidecar_backup)
                except Exception as rollback_exc:  # noqa: BLE001 - 原始失败优先显示
                    rollback_error = f"{type(rollback_exc).__name__}: {short(rollback_exc, 80)}"
            self.refresh()
            self._update_checklist_ui()
            message = (
                f"已加入 {completed} 张，失败：{type(exc).__name__}: {short(exc, 100)}；当前项已回滚"
            )
            if rollback_error:
                message += f"；回滚失败：{rollback_error}"
            self.checklist_enqueue_hint.setText(message)
            return
        self.refresh()
        self._update_checklist_ui()
        self.checklist_enqueue_hint.setText(f"已加入 {completed} 张待标注")

    @staticmethod
    def _frame_source(path: Path) -> str:
        try:
            sidecar = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            sidecar = {}
        if sidecar.get("origin") == "checklist_capture":
            return "checklist"
        if path.name.startswith("reject_") or sidecar.get("gate"):
            return "rejected"
        return "ordinary"

    def _load_saved_frames(self) -> None:
        try:
            self._saved_frames = {
                str(Path(path).resolve()) for path in self.ctx.store.human_frame_paths()
            }
        except Exception:  # noqa: BLE001 - 数据库不可用时保留当前会话状态
            return

    def _export_saved(self, out_path: Path | None = None) -> dict[str, Any] | None:
        source = str(self.source_filter.currentData())
        if out_path is None:
            out_path = resolve("data/reports") / f"saved_human_{source}_{time.time_ns()}.jsonl"
        queue_dir = self.ctx.unknown_frames_dir()
        files = sorted(queue_dir.glob("*.png")) if queue_dir.is_dir() else []
        allowed = [
            path for path in files
            if source == "all" or self._frame_source(path) == source
        ]
        try:
            report = self.ctx.store.export_human_labels_jsonl(out_path, frame_paths=allowed)
        except Exception as exc:  # noqa: BLE001 - 导出失败必须反馈给用户
            self.last_export_report = None
            self.export_hint.setText(f"导出失败：{type(exc).__name__}: {short(exc, 120)}")
            return None
        self.last_export_report = report
        self.export_hint.setText(
            f"已导出 {report['written']} 条｜来源={FRAME_SOURCE_NAMES[source]}｜"
            f"缺失 {len(report['missing_frames'])} 条\n"
            "文件=已保存人工标注 JSONL（完整路径见悬浮提示）\n"
            f"SHA-256={report['out_sha256'][:12]}…"
        )
        self.export_hint.setToolTip(f"{report['out']}\nSHA-256={report['out_sha256']}")
        return report

    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        self.thumbs.clear()
        self._current = None
        self.big.setText("选择左侧画面以预览")
        self.evidence_label.setText("选择左侧画面查看识别详情")
        self.btn_save.setEnabled(True)
        self.btn_save.setText("保存标注")
        d = self.ctx.unknown_frames_dir()
        all_files = sorted(d.glob("*.png"))[-200:] if d.is_dir() else []
        selected_source = str(self.source_filter.currentData())
        hide_saved = self.hide_saved.isChecked()
        source_counts = {source: 0 for source in FRAME_SOURCE_NAMES}
        source_counts["all"] = len(all_files)
        hidden_saved = 0
        files: list[Path] = []
        for path in all_files:
            source = self._frame_source(path)
            source_counts[source] += 1
            if hide_saved and str(path) in self._saved_frames:
                hidden_saved += 1
                continue
            if selected_source == "all" or selected_source == source:
                files.append(path)
        for p in files:
            img = imread_unicode(str(p))
            if img is None:
                continue
            thumb = bgr_to_qimage(img).scaled(160, 90, Qt.KeepAspectRatio,
                                              Qt.SmoothTransformation)
            item = QListWidgetItem(QIcon(QPixmap.fromImage(thumb)), p.name)
            item.setData(Qt.UserRole, str(p))
            item.setToolTip(str(p))
            self.thumbs.addItem(item)
        ids = self.ctx.graph.ids()
        self.screen_combo.clear()
        for sid in ids:
            self.screen_combo.addItem(self._screen_name(sid))
            self.screen_combo.setItemData(self.screen_combo.count() - 1, sid)
        overlay_ids = [sid for sid, n in self.ctx.graph.nodes.items() if getattr(n, "overlay", False)]
        self.overlay_list.clear()
        for sid in overlay_ids:
            item = QListWidgetItem(self._screen_name(sid))
            item.setData(Qt.UserRole, sid)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked)
            self.overlay_list.addItem(item)
        try:
            st = self.ctx.store.label_stats()
        except Exception:  # noqa: BLE001
            st = {}
        kind_names = {"human": "人工", "pseudo": "自动", "rejected": "待确认"}
        kinds = ", ".join(
            f"{kind_names.get(str(kind), str(kind))} {count}"
            for kind, count in (st.get("per_kind") or {}).items()
        ) or "—"
        self.stats_label.setText(
            f"待标注 {len(files)}/{len(all_files)} 张（已隐藏 {hidden_saved}，目录 {d}）｜"
            f"清单 {source_counts['checklist']}、拒识 {source_counts['rejected']}、"
            f"普通 {source_counts['ordinary']}｜标注记录合计 {st.get('total', 0)}、"
            f"待处理 {st.get('pending', 0)}、来源 {kinds}")

    def _screen_name(self, screen_id: str) -> str:
        node = self.ctx.graph.nodes.get(screen_id)
        return str(getattr(node, "cn_name", "") or screen_id)

    def _on_select(self, item: QListWidgetItem) -> None:
        path = Path(item.data(Qt.UserRole))
        self._current = path
        saved = str(path) in self._saved_frames
        self.btn_save.setEnabled(not saved)
        self.btn_save.setText("已保存" if saved else "保存标注")
        img = imread_unicode(str(path))
        if img is None:
            self.big.setText("图片读取失败")
            return
        self.big.set_image(img)
        sidecar_path = path.with_suffix(".json")
        if not sidecar_path.is_file():
            self.evidence_label.setText("没有识别详情（普通待标注画面）")
            return
        try:
            sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
            nn = sidecar.get("nn") or {}
            model = sidecar.get("model") or {}
            candidates = sidecar.get("candidate_labels") or []
            ids = list(self.ctx.graph.ids())
            primary = str(sidecar.get("primary") or "unknown")
            selected = primary if primary in ids and primary != "unknown" else None
            if selected is None:
                selected = next(
                    (name for name in candidates if name in ids and name != "unknown"),
                    None,
                )
            if selected is not None:
                self.screen_combo.setCurrentIndex(self.screen_combo.findData(selected))
            candidate_text = ", ".join(self._screen_name(str(name)) for name in candidates) or "—"
            self.evidence_label.setText(
                f"识别详情：界面={self._screen_name(primary)}｜可信度={sidecar.get('confidence')}｜"
                f"AI 熟悉={nn.get('known')}｜陌生度={nn.get('ood_score')}｜"
                f"模型={nn.get('model_version') or model.get('backend', '?')}\n"
                f"可能选项：{candidate_text}\n"
                f"检查结果：{short(sidecar.get('gate', '—'), 160)}"
            )
        except (OSError, ValueError, TypeError) as e:
            self.evidence_label.setText(f"识别详情读取失败：{type(e).__name__}: {short(e, 100)}")

    def _save(self) -> None:
        if self._current is None:
            self.save_hint.setText("请先在左侧选择一张画面")
            return
        frame_key = str(self._current)
        if frame_key in self._saved_frames:
            self.save_hint.setText("该画面已保存，跳过重复标注")
            return
        sid = str(self.screen_combo.currentData())
        labels = [sid]
        for i in range(self.overlay_list.count()):
            it = self.overlay_list.item(i)
            if it.checkState() == Qt.Checked:
                labels.append(str(it.data(Qt.UserRole)))
        meta: dict[str, Any] = {}
        sidecar_path = self._current.with_suffix(".json")
        if sidecar_path.is_file():
            try:
                meta["rejection"] = json.loads(sidecar_path.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError) as e:
                meta["sidecar_error"] = f"{type(e).__name__}: {e}"
        from astralpilot.memory.experience import LabelRecord
        try:
            self.ctx.store.add_label(LabelRecord(
                frame_path=frame_key, screen_id=sid, labels=";".join(labels),
                kind="human", teacher="gui", confidence=1.0, meta=meta or None))
            self._saved_frames.add(frame_key)
            saved_path = self._current
            self.btn_save.setEnabled(False)
            self.btn_save.setText("已保存")
            self.save_hint.setText(f"已保存：{saved_path.name} -> {';'.join(labels)}")
            self.refresh()
            for i in range(self.thumbs.count()):
                item = self.thumbs.item(i)
                if Path(item.data(Qt.UserRole)) == saved_path:
                    self._on_select(item)
                    break
        except Exception as e:  # noqa: BLE001
            self.save_hint.setText(f"保存失败：{short(e, 100)}")


class QLabelLike(QWidget):
    """自适应缩放的大图预览区。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._img: np.ndarray | None = None
        self._placeholder = BodyLabel("选择左侧画面以预览", self)
        self._placeholder.setAlignment(Qt.AlignCenter)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._placeholder)
        self.setMinimumSize(320, 200)
        self.setStyleSheet("background:#101014;border-radius:8px;")

    def set_image(self, img: np.ndarray) -> None:
        self._img = img
        self._placeholder.setPixmap(QPixmap.fromImage(bgr_to_qimage(img)).scaled(
            self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def setText(self, text: str) -> None:
        self._img = None
        self._placeholder.setPixmap(QPixmap())
        self._placeholder.setText(text)

    def resizeEvent(self, event) -> None:  # noqa: ANN001, N802
        super().resizeEvent(event)
        if self._img is not None:
            self._placeholder.setPixmap(QPixmap.fromImage(bgr_to_qimage(self._img)).scaled(
                self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
