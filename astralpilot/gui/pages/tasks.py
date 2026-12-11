"""任务页：任务选择与参数编辑、运行模式、启停控制、进度与结果指标。"""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog, QGridLayout, QHBoxLayout, QHeaderView,
                               QLabel, QPlainTextEdit, QTableWidgetItem,
                               QVBoxLayout, QWidget)
from qfluentwidgets import (BodyLabel, CaptionLabel, CardWidget, CheckBox, ComboBox,
                            DoubleSpinBox, LineEdit, MessageBox, PrimaryPushButton,
                            ProgressBar, PushButton, SpinBox, StrongBodyLabel,
                            SubtitleLabel, SwitchButton, TableWidget)

from astralpilot.gui.bridge import BusBridge
from astralpilot.gui.context import SCENARIO_NAMES, SCENARIOS, TASK_IDS, TASK_NAMES, GuiContext
from astralpilot.gui.pages import PageBase
from astralpilot.gui.utils import bgr_to_qimage, short
from astralpilot.gui.workers import (EngineWorker, MockStepWorker,
                                     RealModePreflightWorker, load_mock_step_history)

TASK_PARAM_NAMES = {
    "enabled": "启用",
    "sign_in": "每日签到",
    "mail": "领取邮件",
    "assign": "领取委托",
    "training": "完成实训",
    "stamina": "使用体力",
    "auto_dialog": "自动对话",
    "skip_cutscene": "跳过剧情",
    "auto_battle": "自动战斗",
    "max_chapters": "最多推进章节",
    "detect_mode": "宝箱检测方式",
    "max_chests_per_run": "本次最多开箱",
    "max_explore_steps": "最多探索步数",
    "interaction_range": "交互距离",
    "route_mode": "移动方式",
    "max_minutes": "最长运行分钟",
    "target_kills": "目标击杀数",
    "target_harvests": "目标采集数",
    "collect": "自动采集",
    "fight": "自动战斗",
    "chest": "顺路开箱",
    "return_stamina": "消耗体力",
}


class TaskParamEditor(CardWidget):
    """单个任务的参数编辑卡：CheckBox 勾选 + 动态参数控件（改即写回 cfg）。"""

    def __init__(self, task_id: str, ctx: GuiContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.task_id = task_id
        self.ctx = ctx
        grid = QGridLayout(self)
        grid.setContentsMargins(14, 10, 14, 10)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        self.check = CheckBox(TASK_NAMES.get(task_id, task_id), self)
        if task_id == "daily":
            self.check.setChecked(True)
        grid.addWidget(self.check, 0, 0, 1, 2)
        opts: dict[str, Any] = ctx.cfg.get(f"tasks.{task_id}", {}) or {}
        r = 1
        for key, val in opts.items():
            grid.addWidget(BodyLabel(TASK_PARAM_NAMES.get(key, key), self), r, 0)
            w = self._make_editor(key, val)
            grid.addWidget(w, r, 1)
            r += 1
        grid.setColumnStretch(1, 1)

    def _make_editor(self, key: str, val: Any) -> QWidget:
        dotted = f"tasks.{self.task_id}.{key}"
        if isinstance(val, bool):
            w = SwitchButton(self)
            w.setChecked(val)
            w.setOnText("开")
            w.setOffText("关")
            w.checkedChanged.connect(lambda on, d=dotted: self.ctx.cfg.set(d, bool(on)))
            return w
        if isinstance(val, int):
            w = SpinBox(self)
            w.setRange(0, 10**9)
            w.setValue(val)
            w.valueChanged.connect(lambda v, d=dotted: self.ctx.cfg.set(d, int(v)))
            return w
        if isinstance(val, float):
            w = DoubleSpinBox(self)
            w.setRange(0.0, 10**9)
            w.setDecimals(2)
            w.setValue(val)
            w.valueChanged.connect(lambda v, d=dotted: self.ctx.cfg.set(d, float(v)))
            return w
        w = LineEdit(self)
        w.setText(str(val))
        w.textChanged.connect(lambda t, d=dotted: self.ctx.cfg.set(d, t))
        return w


class TasksPage(PageBase):
    """任务运行控制台。run_task 全程在 EngineWorker(QThread) 中执行。"""

    def __init__(self, ctx: GuiContext, bridge: BusBridge, parent: QWidget | None = None) -> None:
        super().__init__("任务", parent)
        self.ctx = ctx
        self.bridge = bridge
        self.setObjectName("tasksPage")
        self.worker: EngineWorker | None = None
        self.step_worker: MockStepWorker | None = None
        self.last_step_report: dict[str, Any] | None = None
        self._step_history_items: list[dict[str, Any]] = []
        self._history_files: dict[str, Path] = {}
        self.mock_step_out_dir: str | None = None
        self.preflight_worker: RealModePreflightWorker | None = None
        self.preflight_report: dict[str, Any] | None = None
        self.diagnostic_result: dict[str, Any] | None = None
        self._preflight_ok = False
        self._diagnostic_gate_ok = False
        self._diagnostic_pending = False
        self._rejection_queued = False
        self._queued_rejections: set[str] = set()
        self.last_progress: Any = None
        self._paused = False
        self._worker_error: str | None = None
        self._recovery_active = False
        self._recovery_kind = "task"
        self._build_ui()
        bridge.engine.connect(self._on_engine)
        bridge.task.connect(self._on_task)
        self._on_engine({"state": "idle"})

    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        # --- 运行模式 --- #
        mode_card = CardWidget(self.body)
        mh = QHBoxLayout(mode_card)
        mh.setContentsMargins(14, 10, 14, 10)
        mh.addWidget(BodyLabel("运行模式", mode_card))
        self.mode_combo = ComboBox(mode_card)
        self.mode_combo.addItems(["练习模式", "游戏模式"])
        self.mode_combo.setCurrentIndex(0)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        mh.addWidget(self.mode_combo)
        mh.addWidget(BodyLabel("练习场景", mode_card))
        self.scenario_combo = ComboBox(mode_card)
        for scenario in SCENARIOS:
            self.scenario_combo.addItem(SCENARIO_NAMES[scenario])
            self.scenario_combo.setItemData(self.scenario_combo.count() - 1, scenario)
        self.scenario_combo.setCurrentIndex(
            self.scenario_combo.findData(str(getattr(self.ctx, "scenario", "daily"))))
        mh.addWidget(self.scenario_combo)
        mh.addWidget(BodyLabel("最多运行步数", mode_card))
        self.steps_spin = SpinBox(mode_card)
        self.steps_spin.setRange(1, 100000)
        self.steps_spin.setValue(400)
        mh.addWidget(self.steps_spin)
        self.btn_preflight = PushButton("运行前检查", mode_card)
        self.btn_preflight.setEnabled(False)
        self.btn_preflight.clicked.connect(self._run_preflight)
        mh.addWidget(self.btn_preflight)
        mh.addStretch(1)
        self.add_widget(mode_card)

        # --- 安全横幅（仅真实模式显示）--- #
        self.banner = CardWidget(self.body)
        self.banner.setStyleSheet(
            "CardWidget{background:#3a2a12;border:1px solid #b8860b;border-radius:8px;}")
        bh = QVBoxLayout(self.banner)
        bh.setContentsMargins(14, 10, 14, 10)
        warn = BodyLabel("安全提示：游戏模式会向游戏发送键鼠输入；检测到人工操作会自动让出控制权；"
                         "按 F12 急停、F11 暂停。请遵守游戏服务条款，风险自负。", self.banner)
        warn.setWordWrap(True)
        warn.setStyleSheet("color:#f5c76a;")
        bh.addWidget(warn)
        self.preflight_label = CaptionLabel("尚未进行运行前检查", self.banner)
        self.preflight_label.setWordWrap(True)
        self.preflight_label.setStyleSheet("color:#f5c76a;")
        bh.addWidget(self.preflight_label)
        self.diagnostic_gate_label = CaptionLabel("识别检查：尚未运行", self.banner)
        self.diagnostic_gate_label.setWordWrap(True)
        self.diagnostic_gate_label.setStyleSheet("color:#f5c76a;")
        bh.addWidget(self.diagnostic_gate_label)
        self.nn_evidence_label = CaptionLabel("识别参考：尚未运行", self.banner)
        self.nn_evidence_label.setWordWrap(True)
        self.nn_evidence_label.setStyleSheet("color:#f5c76a;")
        bh.addWidget(self.nn_evidence_label)
        self.preflight_preview = QLabel("检查通过后显示画面", self.banner)
        self.preflight_preview.setFixedSize(480, 270)
        self.preflight_preview.setStyleSheet(
            "background:#101014;border:1px solid #b8860b;border-radius:6px;color:#8a8a8e;"
        )
        bh.addWidget(self.preflight_preview)
        self.btn_send_diagnostic = PushButton("识别这张画面", self.banner)
        self.btn_send_diagnostic.setEnabled(False)
        self.btn_send_diagnostic.clicked.connect(self._send_preflight_to_diagnostic)
        bh.addWidget(self.btn_send_diagnostic)
        self.btn_enqueue_rejection = PushButton("加入待标注", self.banner)
        self.btn_enqueue_rejection.setEnabled(False)
        self.btn_enqueue_rejection.clicked.connect(self._enqueue_rejected_frame)
        bh.addWidget(self.btn_enqueue_rejection)
        self.banner.setVisible(False)
        self.add_widget(self.banner)

        self.recovery_card = CardWidget(self.body)
        self.recovery_card.setStyleSheet(
            "CardWidget{background:#351b20;border:1px solid #c44b5a;border-radius:8px;}"
        )
        recovery_layout = QVBoxLayout(self.recovery_card)
        recovery_layout.setContentsMargins(14, 10, 14, 10)
        self.recovery_title = StrongBodyLabel("需要处理", self.recovery_card)
        self.recovery_reason = BodyLabel("", self.recovery_card)
        self.recovery_reason.setWordWrap(True)
        self.recovery_advice = CaptionLabel("", self.recovery_card)
        self.recovery_advice.setWordWrap(True)
        self.recovery_preview = QLabel("没有可用画面", self.recovery_card)
        self.recovery_preview.setAlignment(Qt.AlignCenter)
        self.recovery_preview.setFixedSize(360, 203)
        self.recovery_preview.setStyleSheet(
            "background:#101014;border:1px solid #75404a;border-radius:6px;color:#8a8a8e;"
        )
        recovery_layout.addWidget(self.recovery_title)
        recovery_layout.addWidget(self.recovery_reason)
        recovery_layout.addWidget(self.recovery_advice)
        recovery_layout.addWidget(self.recovery_preview)
        recovery_buttons = QHBoxLayout()
        self.btn_retry = PrimaryPushButton("重新练习", self.recovery_card)
        self.btn_retry.clicked.connect(self._retry_recovery)
        self.btn_takeover = PushButton("人工处理", self.recovery_card)
        self.btn_takeover.clicked.connect(self._take_over)
        self.btn_dismiss_recovery = PushButton("收起", self.recovery_card)
        self.btn_dismiss_recovery.clicked.connect(self._dismiss_recovery)
        recovery_buttons.addWidget(self.btn_retry)
        recovery_buttons.addWidget(self.btn_takeover)
        recovery_buttons.addStretch(1)
        recovery_buttons.addWidget(self.btn_dismiss_recovery)
        recovery_layout.addLayout(recovery_buttons)
        self.recovery_card.setVisible(False)
        self.add_widget(self.recovery_card)

        # --- 任务与参数 --- #
        self.add_widget(SubtitleLabel("任务设置", self.body))
        self.editors: dict[str, TaskParamEditor] = {}
        for tid in TASK_IDS:
            ed = TaskParamEditor(tid, self.ctx, self.body)
            self.editors[tid] = ed
            self.add_widget(ed)

        # --- 控制按钮 --- #
        btns = QHBoxLayout()
        self.btn_start = PrimaryPushButton("开始", self.body)
        self.btn_pause = PushButton("暂停", self.body)
        self.btn_resume = PushButton("继续", self.body)
        self.btn_stop = PushButton("停止", self.body)
        self.step_count_spin = SpinBox(self.body)
        self.step_count_spin.setRange(1, 50)
        self.step_count_spin.setValue(1)
        self.btn_step = PushButton("连续试运行", self.body)
        self.btn_step.clicked.connect(self._run_mock_step)
        self.btn_start.clicked.connect(self._start)
        self.btn_pause.clicked.connect(lambda: self._set_pause(True))
        self.btn_resume.clicked.connect(lambda: self._set_pause(False))
        self.btn_stop.clicked.connect(self._stop)
        for b in (self.btn_start, self.step_count_spin, self.btn_step,
                  self.btn_pause, self.btn_resume, self.btn_stop):
            btns.addWidget(b)
        btns.addStretch(1)
        self.status_label = StrongBodyLabel("空闲", self.body)
        btns.addWidget(self.status_label)
        self.add_layout(btns)

        step_card = CardWidget(self.body)
        step_layout = QVBoxLayout(step_card)
        step_layout.setContentsMargins(12, 10, 12, 10)
        self.step_summary = CaptionLabel("尚未执行练习", step_card)
        self.step_summary.setWordWrap(True)
        step_layout.addWidget(self.step_summary)
        previews = QHBoxLayout()
        self.step_before = QLabel("执行前", step_card)
        self.step_after = QLabel("执行后", step_card)
        for preview in (self.step_before, self.step_after):
            preview.setAlignment(Qt.AlignCenter)
            preview.setFixedSize(480, 270)
            preview.setStyleSheet("background:#101014;border-radius:6px;color:#8a8a8e;")
            previews.addWidget(preview)
        step_layout.addLayout(previews)
        self.step_frame_path = CaptionLabel("本步画面：—", step_card)
        self.step_frame_path.setWordWrap(True)
        step_layout.addWidget(self.step_frame_path)
        step_layout.addWidget(SubtitleLabel("识别详情", step_card))
        self.step_evidence = QPlainTextEdit(step_card)
        self.step_evidence.setReadOnly(True)
        self.step_evidence.setMinimumHeight(140)
        self.step_evidence.setPlainText("尚未执行练习")
        step_layout.addWidget(self.step_evidence)
        self.add_widget(step_card)

        self.add_widget(SubtitleLabel("运行记录", self.body))
        self.step_history_path = CaptionLabel("记录文件：尚未保存", self.body)
        self.step_history_path.setWordWrap(True)
        self.add_widget(self.step_history_path)
        self.step_history = TableWidget(self.body)
        self.step_history.setColumnCount(8)
        self.step_history.setRowCount(0)
        self.step_history.setHorizontalHeaderLabels(
            ["步", "当前目标", "前 → 后", "动作", "识别", "成功", "AI 熟悉", "陌生度"])
        self.step_history.verticalHeader().setVisible(False)
        self.step_history.setEditTriggers(TableWidget.NoEditTriggers)
        for column in range(7):
            self.step_history.horizontalHeader().setSectionResizeMode(
                column, QHeaderView.ResizeToContents)
        self.step_history.horizontalHeader().setStretchLastSection(True)
        self.step_history.setMinimumHeight(150)
        self.step_history.itemSelectionChanged.connect(self._on_history_row_selected)
        self.add_widget(self.step_history)

        history_row = QHBoxLayout()
        self.btn_refresh_history = PushButton("刷新记录", self.body)
        self.btn_refresh_history.clicked.connect(self._refresh_history_files)
        history_row.addWidget(self.btn_refresh_history)
        self.history_files_combo = ComboBox(self.body)
        history_row.addWidget(self.history_files_combo, 1)
        self.btn_load_history = PushButton("打开运行记录", self.body)
        self.btn_load_history.clicked.connect(self._load_history_file)
        history_row.addWidget(self.btn_load_history)
        self.history_browser_status = CaptionLabel("", self.body)
        history_row.addWidget(self.history_browser_status, 1)
        self.add_layout(history_row)
        self._refresh_history_files()

        # --- 进度与结果 --- #
        prog_card = CardWidget(self.body)
        pv = QVBoxLayout(prog_card)
        pv.setContentsMargins(14, 10, 14, 10)
        self.progress = ProgressBar(prog_card)
        self.progress.setRange(0, 100)
        pv.addWidget(self.progress)
        self.subgoal_label = CaptionLabel("当前目标：—", prog_card)
        pv.addWidget(self.subgoal_label)
        pv.addWidget(SubtitleLabel("运行结果", prog_card))
        self.metrics = TableWidget(prog_card)
        self.metrics.setColumnCount(2)
        self.metrics.setRowCount(0)
        self.metrics.setHorizontalHeaderLabels(["项目", "结果"])
        self.metrics.verticalHeader().setVisible(False)
        self.metrics.setEditTriggers(TableWidget.NoEditTriggers)
        self.metrics.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.metrics.horizontalHeader().setStretchLastSection(True)
        self.metrics.setMinimumHeight(240)
        pv.addWidget(self.metrics)
        self.add_widget(prog_card)
        self.finish()

    # ------------------------------------------------------------------ #
    def _on_mode_changed(self, idx: int) -> None:
        real = idx == 1
        self.banner.setVisible(real)
        self.scenario_combo.setEnabled(not real)
        self.btn_preflight.setEnabled(real)
        self.btn_send_diagnostic.setEnabled(False)
        self._preflight_ok = False
        self.preflight_report = None
        self._reset_diagnostic_gate()
        self.preflight_preview.clear()
        self.preflight_preview.setText("检查通过后显示画面")
        self.preflight_label.setText("尚未进行运行前检查" if real else "练习模式无需检查")
        self.ctx.mode = "real" if real else "mock"
        if self._recovery_active:
            self.recovery_advice.setText(self._recovery_advice(self.recovery_reason.text(), real))
        self._refresh_mock_step_button()

    def _reset_diagnostic_gate(self, text: str = "识别检查：尚未运行") -> None:
        self.diagnostic_result = None
        self._diagnostic_gate_ok = False
        self._diagnostic_pending = False
        self._rejection_queued = False
        self.btn_enqueue_rejection.setEnabled(False)
        self.btn_enqueue_rejection.setText("加入待标注")
        self.diagnostic_gate_label.setText(text)
        self.nn_evidence_label.setText("识别参考：尚未运行")

    @staticmethod
    def _recovery_advice(message: str, real: bool) -> str:
        if "未找到游戏窗口" in message:
            return "请打开游戏并保持窗口可见，再重新运行“运行前检查”。"
        if "识别检查" in message or "陌生" in message or "unknown" in message.lower():
            return "请打开“画面识别”检查当前画面；陌生画面可先加入待标注。"
        if "人工接管" in message:
            return "自动操作已停止，请人工完成当前步骤后再开始。"
        if "GameStuckError" in message or "TooManyClicksError" in message:
            return "请人工查看游戏画面，排除卡住或弹窗状态后再重试。"
        if real:
            return "请先人工查看游戏并停止自动操作；重试前必须重新完成运行前检查和识别检查。"
        return "可保留当前任务设置，点击“重新练习”；若仍失败，请查看日志页。"

    def _show_recovery(self, title: str, message: str, kind: str = "task") -> None:
        self._recovery_active = True
        self._recovery_kind = kind
        self.recovery_title.setText(title)
        self.recovery_reason.setText(message)
        real = self.mode_combo.currentIndex() == 1
        self.recovery_advice.setText(self._recovery_advice(message, real))
        self.recovery_preview.clear()
        self.recovery_preview.setText("没有可用画面")
        preview = getattr(self.ctx, "preview_frame", None)
        if preview is not None:
            try:
                image = preview()
                if image is not None:
                    self.recovery_preview.setPixmap(
                        QPixmap.fromImage(bgr_to_qimage(image)).scaled(
                            self.recovery_preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation,
                        )
                    )
            except Exception:  # noqa: BLE001 - 恢复卡必须优先展示错误本身
                pass
        self.recovery_card.setVisible(True)
        self._refresh_mock_step_button()

    def _clear_recovery(self) -> None:
        self._recovery_active = False
        self._recovery_kind = "task"
        self.recovery_reason.clear()
        self.recovery_advice.clear()
        self.recovery_preview.clear()
        self.recovery_preview.setText("没有可用画面")
        self.recovery_card.setVisible(False)
        self._refresh_mock_step_button()

    def _dismiss_recovery(self) -> None:
        self._clear_recovery()

    def _retry_recovery(self) -> None:
        if not self._recovery_active or self.mode_combo.currentIndex() != 0:
            return
        kind = self._recovery_kind
        self._clear_recovery()
        if kind == "step":
            self._run_mock_step()
        else:
            self._start()

    def _take_over(self) -> None:
        if not self._recovery_active:
            return
        if self.worker is not None:
            self.worker.abort_chain()
        if self.step_worker is not None and self.step_worker.isRunning():
            self.step_worker.request_stop()
        engine = self.ctx.engine
        if engine is not None:
            engine.request_stop()
        self.status_label.setText("已请求停止自动操作，请人工处理")
        self.btn_takeover.setEnabled(False)

    def _run_preflight(self) -> None:
        if self.mode_combo.currentIndex() != 1:
            return
        if self.preflight_worker is not None and self.preflight_worker.isRunning():
            return
        if self.worker is not None and self.worker.isRunning():
            return
        self._preflight_ok = False
        self.preflight_report = None
        self.btn_send_diagnostic.setEnabled(False)
        self._reset_diagnostic_gate()
        self.preflight_preview.clear()
        self.preflight_preview.setText("检查通过后显示画面")
        self.btn_preflight.setEnabled(False)
        self.preflight_label.setText("正在检查游戏窗口与画面比例…")
        self.status_label.setText("正在运行前检查…")
        self.preflight_worker = RealModePreflightWorker(
            self.ctx.cfg, self,
            wait_seconds=float(self.ctx.cfg.get("game.preflight_wait_seconds", 0.0)),
            interval_seconds=float(self.ctx.cfg.get("game.preflight_interval_seconds", 0.5)),
            capture_attempt_limit=int(self.ctx.cfg.get("game.preflight_capture_attempts", 1)),
        )
        self.preflight_worker.done.connect(self._on_preflight_done)
        self.preflight_worker.failed.connect(self._on_preflight_failed)
        self.preflight_worker.start()

    def _on_preflight_done(self, report: dict[str, Any]) -> None:
        real = self.mode_combo.currentIndex() == 1
        if not real:
            return
        pixmap = QPixmap(str(report.get("path", "")))
        if pixmap.isNull():
            self._on_preflight_failed("ValueError: 检查画面无法读取")
            return
        self.preflight_report = dict(report)
        self._preflight_ok = True
        self.btn_preflight.setEnabled(True)
        self.btn_send_diagnostic.setEnabled(True)
        self.preflight_preview.setPixmap(pixmap.scaled(
            self.preflight_preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation,
        ))
        self.preflight_label.setText(
            f"运行前检查通过：{report.get('title') or '游戏窗口'}｜"
            f"{report.get('width')}x{report.get('height')}｜"
            f"{float(report.get('elapsed_ms', 0.0)):.2f}ms｜未发送输入"
        )
        self.status_label.setText("运行前检查通过，请识别这张画面")

    def _on_preflight_failed(self, message: str) -> None:
        real = self.mode_combo.currentIndex() == 1
        self._preflight_ok = False
        self.preflight_report = None
        self.btn_send_diagnostic.setEnabled(False)
        self._reset_diagnostic_gate()
        self.preflight_preview.clear()
        self.preflight_preview.setText("检查通过后显示画面")
        self.btn_preflight.setEnabled(real)
        self.preflight_label.setText(f"运行前检查失败：{short(message, 140)}")
        self.status_label.setText(f"运行前检查失败：{short(message, 90)}")

    def _send_preflight_to_diagnostic(self) -> None:
        if not self._preflight_ok or self.preflight_report is None:
            self.status_label.setText("请先完成运行前检查")
            return
        window = self.window()
        diagnostic = getattr(window, "diagnostic", None)
        if diagnostic is None:
            self.status_label.setText("画面识别页不可用")
            return
        selected = self._selected_tasks()
        task_id = selected[0] if selected else "daily"
        self._reset_diagnostic_gate("识别检查：正在分析检查画面…")
        self._diagnostic_pending = True
        window.switchTo(diagnostic)
        if not diagnostic.analyze_image(
            self.preflight_report["path"], task_id, notify_preflight=True,
        ):
            self._reset_diagnostic_gate("识别检查：分析未启动")
            self.status_label.setText("检查画面无法送入识别")

    def _on_preflight_diagnostic_done(self, result: dict[str, Any]) -> None:
        if not self._diagnostic_pending or not self._preflight_ok or self.preflight_report is None:
            return
        self._diagnostic_pending = False
        if str(result.get("image_path", "")) != str(self.preflight_report.get("path", "")):
            self._reset_diagnostic_gate("识别检查：结果与当前画面不匹配")
            return
        # 识别检查必须与融合层同口径（round35 G38）：融合层现在要求
        # 「最终置信 >= min_known_confidence」才宣称已知，这里读同一个键，
        # 避免 GUI 与融合层各判各的（原来这里读 unknown_threshold，融合层不读它）。
        threshold = float(self.ctx.cfg.get(
            "perception.fusion.min_known_confidence",
            self.ctx.cfg.get("perception.fusion.unknown_threshold", 0.45),
        ))
        confidence = float(result.get("confidence", 0.0))
        known = bool(result.get("known", False))
        primary = str(result.get("primary", "unknown"))
        nn = result.get("nn") or {}
        model = result.get("model") or {}
        nn_known = bool(nn) and bool(nn.get("known", False))
        passed = (
            known and nn_known and primary not in ("", "unknown")
            and confidence >= threshold
        )
        self.diagnostic_result = dict(result)
        self._diagnostic_gate_ok = passed
        self.btn_enqueue_rejection.setEnabled(not passed)
        if nn:
            labels = nn.get("labels") or {}
            top = sorted(labels.items(), key=lambda item: float(item[1]), reverse=True)[:3]
            top_text = ", ".join(f"{name}={float(score):.3f}" for name, score in top)
            version = nn.get("model_version") or model.get("model_version") or model.get("backend", "?")
            self.nn_evidence_label.setText(
                f"识别参考：模型={version}｜熟悉={nn.get('known')}｜"
                f"陌生度={nn.get('ood_score')}｜参考={top_text or '—'}"
            )
        else:
            self.nn_evidence_label.setText("识别参考：无 AI 判断信息")
        if passed:
            self.diagnostic_gate_label.setText(
                f"识别检查通过：{primary}｜可信度={confidence:.3f}｜要求={threshold:.3f}"
            )
            self.status_label.setText("识别检查通过，可以进行风险确认")
        else:
            self.diagnostic_gate_label.setText(
                f"识别检查未通过：可信={known}｜AI熟悉={nn_known}｜界面={primary}｜"
                f"可信度={confidence:.3f}｜要求={threshold:.3f}"
            )
            self.status_label.setText("识别检查未通过，不能进行游戏操作确认")

    def _on_preflight_diagnostic_failed(self, message: str) -> None:
        if not self._diagnostic_pending:
            return
        self._reset_diagnostic_gate(f"识别检查失败：{short(message, 120)}")
        self.status_label.setText("识别检查失败，不能进行游戏操作确认")

    def _enqueue_rejected_frame(self) -> None:
        if self._diagnostic_gate_ok or self.preflight_report is None or self.diagnostic_result is None:
            self.status_label.setText("当前画面无需加入待标注")
            return
        if self._rejection_queued:
            self.status_label.setText("当前画面已在待标注中")
            return
        try:
            from astralpilot.memory.experience import LabelRecord

            source = Path(self.preflight_report["path"])
            data = source.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            if digest in self._queued_rejections:
                self._rejection_queued = True
                self.btn_enqueue_rejection.setEnabled(False)
                self.btn_enqueue_rejection.setText("已加入待标注")
                self.status_label.setText("当前画面已在待标注中")
                return
            queue_dir = self.ctx.unknown_frames_dir()
            queue_dir.mkdir(parents=True, exist_ok=True)
            target = queue_dir / f"reject_{digest[:16]}.png"
            if not target.exists():
                shutil.copyfile(source, target)
            nn = self.diagnostic_result.get("nn") or {}
            labels = sorted(
                (nn.get("labels") or {}).items(),
                key=lambda item: float(item[1]), reverse=True,
            )[:5]
            candidate_ids = [name for name, _ in labels]
            queued_at = datetime.now(timezone.utc).isoformat()
            sidecar = {
                "queued_at": queued_at,
                "source_frame": str(source),
                "source_sha256": digest,
                "primary": self.diagnostic_result.get("primary"),
                "confidence": self.diagnostic_result.get("confidence"),
                "known": self.diagnostic_result.get("known"),
                "candidate_labels": candidate_ids,
                "nn": nn,
                "model": self.diagnostic_result.get("model"),
                "gate": self.diagnostic_gate_label.text(),
            }
            target.with_suffix(".json").write_text(
                json.dumps(sidecar, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            label_id = self.ctx.store.add_label(LabelRecord(
                frame_path=str(target),
                screen_id=str(self.diagnostic_result.get("primary") or "unknown"),
                labels=";".join(candidate_ids),
                kind="rejected",
                teacher="real_mode_gate",
                confidence=float(self.diagnostic_result.get("confidence", 0.0)),
                meta=sidecar,
            ))
        except Exception as e:  # noqa: BLE001
            self.status_label.setText(f"加入待标注失败：{type(e).__name__}: {short(e, 100)}")
            return
        self._queued_rejections.add(digest)
        self._rejection_queued = True
        self.btn_enqueue_rejection.setEnabled(False)
        self.btn_enqueue_rejection.setText("已加入待标注")
        self.status_label.setText(f"画面已加入待标注：label_id={label_id}")
        window = self.window()
        labeling = getattr(window, "labeling", None)
        if labeling is not None:
            window.switchTo(labeling)
            labeling.refresh()

    def _selected_tasks(self) -> list[str]:
        return [tid for tid, ed in self.editors.items() if ed.check.isChecked()]

    def _confirm_real_execution(self) -> bool:
        dialog = MessageBox(
            "真实游戏输入风险确认",
            "此操作将向《崩坏：星穹铁道》发送键鼠输入。\n\n"
            "第三方自动化可能违反游戏公平运营规定，并可能导致不可逆封号。\n"
            "本项目不读取游戏内存、不注入 DLL、不加载内核驱动。\n\n"
            "请确认你已了解风险并愿意自行承担后果。",
            self.window(),
        )
        dialog.yesButton.setText("我已知晓风险，允许发送输入")
        dialog.cancelButton.setText("取消，不发送输入")
        dialog.cancelButton.setDefault(True)
        dialog.yesButton.setDefault(False)
        dialog.cancelButton.setFocus()
        return dialog.exec() == QDialog.Accepted

    def _start(self) -> None:
        if self.step_worker is not None and self.step_worker.isRunning():
            self.status_label.setText("练习执行中，请等待完成")
            return
        tids = self._selected_tasks()
        if not tids:
            self.status_label.setText("请先勾选至少一个任务")
            return
        if self.worker is not None and self.worker.isRunning():
            return
        if self.preflight_worker is not None and self.preflight_worker.isRunning():
            self.status_label.setText("运行前检查进行中，请等待完成")
            return
        mode = "real" if self.mode_combo.currentIndex() == 1 else "mock"
        if mode == "real" and not self._preflight_ok:
            self.status_label.setText("请先完成运行前检查")
            return
        if mode == "real" and not self._diagnostic_gate_ok:
            self.status_label.setText("请先通过识别检查（识别这张画面）")
            return
        if mode == "real" and not self._confirm_real_execution():
            self.status_label.setText("已取消真实模式执行；未创建引擎或输入控制器")
            return
        scenario = str(self.scenario_combo.currentData())
        self._paused = False
        self._worker_error = None
        self._clear_recovery()
        self.metrics.setRowCount(0)
        self.progress.setValue(0)
        self.worker = EngineWorker(self.ctx, mode, scenario, tids, self.steps_spin.value(), self)
        self.worker.message.connect(self.status_label.setText)
        self.worker.failed.connect(self._on_worker_failed)
        self.worker.finished.connect(self._on_worker_done)
        self._preflight_ok = False
        self.btn_send_diagnostic.setEnabled(False)
        self._reset_diagnostic_gate("识别检查已使用，下次游戏运行需重新检查")
        if mode == "real":
            self.preflight_label.setText("检查已使用，下次游戏运行需重新检查")
        self.worker.start()

    def _set_pause(self, on: bool) -> None:
        e = self.ctx.engine
        if e is not None:
            e.pause(on)
            self._paused = on

    def _stop(self) -> None:
        if self.step_worker is not None and self.step_worker.isRunning():
            self.step_worker.request_stop()
            self.status_label.setText("正在停止连续试运行…")
            return
        e = self.ctx.engine
        if self.worker is not None:
            self.worker.abort_chain()
        if e is not None:
            e.request_stop()
        self.status_label.setText("停止请求已发出…")

    def _refresh_mock_step_button(self) -> None:
        running = self.worker is not None and self.worker.isRunning()
        preflight = self.preflight_worker is not None and self.preflight_worker.isRunning()
        stepping = self.step_worker is not None and self.step_worker.isRunning()
        enabled = not running and not preflight and not stepping and self.mode_combo.currentIndex() == 0
        self.btn_step.setEnabled(enabled)
        self.step_count_spin.setEnabled(enabled)
        self.btn_stop.setEnabled(running or stepping)
        self.btn_load_history.setEnabled(enabled and bool(self._history_files))
        mock_mode = self.mode_combo.currentIndex() == 0
        self.btn_retry.setEnabled(self._recovery_active and enabled and mock_mode)
        self.btn_retry.setText("重新练习" if mock_mode else "游戏模式需重新检查")
        self.btn_takeover.setEnabled(self._recovery_active)
        self.btn_dismiss_recovery.setEnabled(self._recovery_active)

    def _run_mock_step(self) -> None:
        if self.mode_combo.currentIndex() != 0:
            self.status_label.setText("试运行仅允许练习模式")
            return
        if self.worker is not None and self.worker.isRunning():
            self.status_label.setText("任务运行中，不能同时试运行")
            return
        if self.preflight_worker is not None and self.preflight_worker.isRunning():
            self.status_label.setText("运行前检查进行中，请等待完成")
            return
        if self.step_worker is not None and self.step_worker.isRunning():
            return
        selected = self._selected_tasks()
        task_id = selected[0] if selected else "daily"
        self._clear_recovery()
        self.step_summary.setText("正在执行连续试运行…")
        self.step_evidence.setPlainText("正在收集识别信息…")
        self._step_history_items = []
        self.step_history.setRowCount(0)
        self.step_history_path.setText("记录文件：正在保存…")
        self.status_label.setText("正在练习模式执行连续试运行…")
        self.step_worker = MockStepWorker(
            self.ctx, str(self.scenario_combo.currentData()), task_id, mode="mock",
            out_dir=self.mock_step_out_dir, steps=self.step_count_spin.value(), parent=self)
        self.step_worker.done.connect(self._on_mock_step_done)
        self.step_worker.step_done.connect(self._on_mock_step_progress)
        self.step_worker.failed.connect(self._on_mock_step_failed)
        self.step_worker.start()
        self._refresh_mock_step_button()
        self._refresh_history_files()

    def _on_mock_step_progress(self, item: dict[str, Any]) -> None:
        self._step_history_items.append(dict(item))
        self._render_step_history(self._step_history_items)
        self.status_label.setText(f"连续试运行已执行 {len(self._step_history_items)} 步，可停止")

    def _on_mock_step_done(self, report: dict[str, Any]) -> None:
        self.last_step_report = dict(report)
        before = QPixmap(str(report["before_frame"]))
        after = QPixmap(str(report["after_frame"]))
        self.step_before.setPixmap(before.scaled(
            self.step_before.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.step_after.setPixmap(after.scaled(
            self.step_after.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        record = report["record"]
        self.step_summary.setText(
            f"连续试运行：{report['before']['screen_id']}#{report['before']['step_index']} -> "
            f"{report['after']['screen_id']}#{report['after']['step_index']}｜"
            f"步数={report['steps_executed']}/{report['steps_requested']}｜"
            f"停止={report['stop_reason']}｜任务={TASK_NAMES.get(str(report['task_id']), report['task_id'])}｜"
            f"末动作={record['action']}｜成功={record['ok']}｜"
            f"末识别={record['screen_id']}/{record['confidence']:.3f}｜"
            f"耗时={report['wall_ms']:.2f}ms｜未连接游戏"
        )
        self.step_evidence.setPlainText(
            json.dumps(report.get("evidence") or {}, ensure_ascii=False, indent=2))
        self._render_step_history(report.get("history") or [])
        self.step_history_path.setText(
            f"记录文件：{report.get('history_path', '保存失败')}｜"
            f"文件校验={report.get('history_sha256', '—')}")
        self.status_label.setText(
            "连续试运行已停止" if report.get("stop_reason") == "user_stopped"
            else "连续试运行完成")
        if record.get("ok") is False:
            self.status_label.setText("试运行失败：最后一步未成功")
            self._show_recovery("连续试运行失败", "最后一步操作未成功，请查看识别详情。", kind="step")
        self._refresh_mock_step_button()
        self._refresh_history_files()

    def _render_step_history(self, history: list[dict[str, Any]],
                             select_first: bool = False) -> None:
        self.step_history.blockSignals(True)
        self.step_history.setRowCount(len(history))
        self.step_history.clearSelection()
        for r, item in enumerate(history):
            record = item["record"]
            nn = (item.get("evidence") or {}).get("nn") or {}
            cells = (
                str(item["step"]),
                str(item["subgoal"]),
                f"{item['before']['screen_id']}#{item['before']['step_index']} -> "
                f"{item['after']['screen_id']}#{item['after']['step_index']}",
                str(record["action"]),
                f"{record['screen_id']}/{record['confidence']:.3f}",
                "是" if record["ok"] else "否",
                "是" if nn.get("known") else "否",
                f"{float(nn.get('ood_score', 0.0)):.4f}",
            )
            for c, text in enumerate(cells):
                self.step_history.setItem(r, c, QTableWidgetItem(text))
        if select_first and history:
            self.step_history.setCurrentCell(0, 0)
        self.step_history.blockSignals(False)
        if select_first and history:
            self._show_history_item(history[0])

    def _on_history_row_selected(self) -> None:
        row = self.step_history.currentRow()
        if row < 0 or row >= len(self._step_history_items):
            return
        self._show_history_item(self._step_history_items[row])

    def _show_history_item(self, item: dict[str, Any]) -> None:
        record = item["record"]
        nn = (item.get("evidence") or {}).get("nn") or {}
        self.step_summary.setText(
            f"记录步骤 {item['step']}：{item['before']['screen_id']}#{item['before']['step_index']} -> "
            f"{item['after']['screen_id']}#{item['after']['step_index']}｜"
            f"当前目标={item['subgoal']}｜动作={record['action']}｜成功={record['ok']}｜"
            f"识别={record['screen_id']}/{record['confidence']:.3f}｜"
            f"AI熟悉={nn.get('known')}｜陌生度={nn.get('ood_score')}｜只读"
        )
        self.step_evidence.setPlainText(
            json.dumps(item.get("evidence") or {}, ensure_ascii=False, indent=2))
        frame_path = item.get("frame_path")
        self.step_frame_path.setText(f"本步画面：{frame_path or '记录中没有该步画面'}")
        self._set_step_preview(self.step_before, frame_path, "记录中没有该步画面")
        index = int(item["step"]) - 1
        next_item = self._step_history_items[index + 1] if index + 1 < len(self._step_history_items) else None
        after_path = next_item.get("frame_path") if next_item else (self.last_step_report or {}).get("after_frame")
        self._set_step_preview(self.step_after, after_path, "没有执行后画面")

    @staticmethod
    def _set_step_preview(label: QLabel, path: str | None, placeholder: str) -> None:
        pixmap = QPixmap(str(path)) if path else QPixmap()
        if pixmap.isNull():
            label.setPixmap(QPixmap())
            label.setText(placeholder)
            return
        label.setPixmap(pixmap.scaled(label.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _refresh_history_files(self) -> None:
        from astralpilot.core.config import resolve

        directory = Path(self.mock_step_out_dir) if self.mock_step_out_dir else resolve("data/reports/mock_step")
        files = sorted(directory.glob("mock_step_run_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:100]
        current = self.history_files_combo.currentText()
        self._history_files = {path.name: path for path in files}
        self.history_files_combo.blockSignals(True)
        self.history_files_combo.clear()
        self.history_files_combo.addItems(list(self._history_files))
        if current in self._history_files:
            self.history_files_combo.setCurrentText(current)
        self.history_files_combo.blockSignals(False)
        self.history_browser_status.setText(f"找到 {len(files)} 个运行记录")
        self.btn_load_history.setEnabled(bool(files))

    def _load_history_file(self) -> None:
        name = self.history_files_combo.currentText()
        path = self._history_files.get(name)
        if path is None:
            self.history_browser_status.setText("请先选择运行记录")
            return
        try:
            report, digest = load_mock_step_history(path)
            before = QPixmap(str(report["before_frame"]))
            after = QPixmap(str(report["after_frame"]))
            self.step_before.setPixmap(before.scaled(
                self.step_before.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
            self.step_after.setPixmap(after.scaled(
                self.step_after.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
            report["history_path"] = str(path)
            report["history_sha256"] = digest
            self.last_step_report = report
            self._step_history_items = list(report["history"])
            record = report["record"]
            self.step_summary.setText(
                f"记录回放：{report['before']['screen_id']}#{report['before']['step_index']} -> "
                f"{report['after']['screen_id']}#{report['after']['step_index']}｜"
                f"步数={report['steps_executed']}/{report['steps_requested']}｜"
                f"停止={report['stop_reason']}｜任务={TASK_NAMES.get(str(report['task_id']), report['task_id'])}｜"
                f"末动作={record['action']}｜成功={record['ok']}｜只读"
            )
            self._render_step_history(self._step_history_items, select_first=True)
            self.step_history_path.setText(f"记录文件：{path}｜文件校验={digest}")
            self.history_browser_status.setText(f"已打开：{name}（只读）")
            self.status_label.setText("运行记录已打开（未执行动作）")
        except Exception as e:  # noqa: BLE001
            self.history_browser_status.setText(f"加载失败：{type(e).__name__}: {short(e, 100)}")

    def _on_mock_step_failed(self, message: str) -> None:
        self.step_summary.setText(f"连续试运行失败：{message}")
        self.step_evidence.setPlainText("没有识别信息（试运行失败）")
        self._step_history_items = []
        self.step_history.setRowCount(0)
        self.step_history_path.setText("记录文件：未保存（执行失败）")
        self.status_label.setText(f"试运行失败：{short(message, 90)}")
        self._show_recovery("连续试运行失败", message, kind="step")
        self._refresh_mock_step_button()

    def _on_worker_failed(self, msg: str) -> None:
        self._worker_error = msg
        self.status_label.setText(f"失败：{short(msg, 90)}")
        self._show_recovery("运行失败", msg)

    def _on_worker_done(self) -> None:
        self.last_progress = getattr(self.worker, "progress", None)
        progress_status = getattr(getattr(self.last_progress, "status", None), "value", None)
        if self._worker_error is not None:
            self.status_label.setText(f"失败：{short(self._worker_error, 90)}")
        elif progress_status == "failed":
            message = str(getattr(self.last_progress, "message", "") or "任务未完成")
            self.status_label.setText(f"失败：{short(message, 90)}")
            if not self._recovery_active:
                self._show_recovery("任务未完成", message)
        elif not self._recovery_active:
            self.status_label.setText("空闲")
        self._worker_error = None
        self._refresh_mock_step_button()

    # ------------------------------------------------------------------ #
    def _on_engine(self, data: dict[str, Any]) -> None:
        state = str(data.get("state", "idle"))
        running = state in ("running", "paused", "stopping")
        zh = {"running": "运行中", "paused": "已暂停", "stopping": "停止中", "idle": "空闲"}
        if state == "idle" and self._recovery_active:
            self.status_label.setText(f"失败：{short(self.recovery_reason.text(), 90)}")
        else:
            self.status_label.setText(zh.get(state, state))
        self.btn_start.setEnabled(not running)
        self.btn_pause.setEnabled(state == "running")
        self.btn_resume.setEnabled(state == "paused")
        self.btn_stop.setEnabled(running)
        for ed in self.editors.values():
            ed.check.setEnabled(not running)
        self.mode_combo.setEnabled(not running)
        self._refresh_mock_step_button()
        preflight_running = self.preflight_worker is not None and self.preflight_worker.isRunning()
        self.btn_preflight.setEnabled(
            not running and not preflight_running and self.mode_combo.currentIndex() == 1
        )
        self.btn_send_diagnostic.setEnabled(not running and self._preflight_ok)

    def _on_task(self, data: dict[str, Any]) -> None:
        self.progress.setValue(int(float(data.get("percent", 0.0))))
        self.subgoal_label.setText(f"当前目标：{data.get('message', '—')}")
        status = str(data.get("status", ""))
        if status == "failed":
            message = str(data.get("message", "") or "任务未完成")
            self.status_label.setText(f"失败：{short(message, 90)}")
            self._show_recovery("任务未完成", message)
        if status in ("success", "failed", "paused"):
            metrics = data.get("metrics") or {}
            if metrics:
                self._fill_metrics(status, metrics)

    def _fill_metrics(self, status: str, m: dict[str, Any]) -> None:
        keys = ("steps", "reward_total", "oracle_reward", "unknown_rate", "q_updates",
                "screen_distribution", "reward_by_component", "estimator", "label_stats")
        rows: list[tuple[str, str]] = [("status", status)]
        for k in keys:
            if k in m:
                rows.append((k, short(m[k], 160)))
        perc = m.get("perception") or {}
        if perc:
            rows.append(("识别平均耗时(ms)", short({k: perc[k] for k in
                        ("avg_total_ms", "avg_template_ms", "avg_ocr_ms", "avg_nn_ms")
                        if k in perc})))
        self.metrics.setRowCount(len(rows))
        for r, (k, v) in enumerate(rows):
            self.metrics.setItem(r, 0, QTableWidgetItem(k))
            item = QTableWidgetItem(v)
            item.setToolTip(v)
            self.metrics.setItem(r, 1, item)
