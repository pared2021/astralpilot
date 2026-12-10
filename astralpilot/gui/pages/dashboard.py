"""仪表盘：实时画面预览 + 识别状态卡片 + 步骤日志表。"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QGridLayout, QHBoxLayout, QHeaderView, QLabel,
                               QTableWidgetItem, QVBoxLayout, QWidget)
from qfluentwidgets import (BodyLabel, CaptionLabel, CardWidget, ProgressBar,
                            PrimaryPushButton, PushButton, StrongBodyLabel,
                            SubtitleLabel, TableWidget)

from astralpilot.gui.bridge import BusBridge
from astralpilot.gui.context import SCENARIO_NAMES, GuiContext
from astralpilot.gui.pages import PageBase
from astralpilot.gui.utils import bgr_to_qimage, fmt_ts, short

MAX_STEP_ROWS = 500
STEP_COLS = ("步", "时间", "界面", "可信度", "识别成功", "动作", "操作依据", "得分", "耗时(ms)", "原因")


class DashboardPage(PageBase):
    """订阅 Ev.SCREEN / Ev.ACTION / Ev.STEP / Ev.ENGINE，用定时器刷新预览。"""

    def __init__(self, ctx: GuiContext, bridge: BusBridge, parent: QWidget | None = None) -> None:
        super().__init__("首页", parent)
        self.ctx = ctx
        self.setObjectName("dashboardPage")
        self._engine_state = "idle"
        self._build_ui()
        self._connect(bridge)

        fps = max(1, int(ctx.cfg.get("gui.preview_fps", 10)))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh_preview)
        self.timer.start(int(1000 / fps))

    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        guide_card = CardWidget(self.body)
        guide = QVBoxLayout(guide_card)
        guide.setContentsMargins(14, 10, 14, 10)
        guide.addWidget(SubtitleLabel("快速开始", guide_card))
        self.guide_label = BodyLabel(
            "先在练习模式熟悉流程，不会操作真实游戏。", guide_card)
        self.guide_label.setWordWrap(True)
        guide.addWidget(self.guide_label)
        actions = QHBoxLayout()
        self.btn_practice = PrimaryPushButton("去练习", guide_card)
        self.btn_practice.clicked.connect(self._open_practice)
        self.btn_diagnostic = PushButton("识别一张画面", guide_card)
        self.btn_diagnostic.clicked.connect(self._open_diagnostic)
        self.btn_settings = PushButton("打开设置", guide_card)
        self.btn_settings.clicked.connect(self._open_settings)
        actions.addWidget(self.btn_practice)
        actions.addWidget(self.btn_diagnostic)
        actions.addWidget(self.btn_settings)
        actions.addStretch(1)
        guide.addLayout(actions)
        self.add_widget(guide_card)

        top = QHBoxLayout()
        top.setSpacing(12)

        # --- 左：画面预览 --- #
        prev_card = CardWidget(self.body)
        pv = QVBoxLayout(prev_card)
        self.preview = QLabel(prev_card)
        self.preview.setMinimumSize(640, 360)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet("background:#101014;border-radius:8px;color:#8a8a8e;")
        self.preview.setText("等待画面…（在“任务”页开始练习或连接游戏）")
        pv.addWidget(self.preview)
        self.preview_hint = CaptionLabel("", prev_card)
        pv.addWidget(self.preview_hint)
        top.addWidget(prev_card, stretch=3)

        # --- 右：状态卡片 --- #
        right = QVBoxLayout()
        right.setSpacing(8)
        status_card = CardWidget(self.body)
        sg = QGridLayout(status_card)
        sg.setContentsMargins(14, 12, 14, 12)
        sg.setHorizontalSpacing(14)
        sg.setVerticalSpacing(6)

        def key_label(r: int, text: str) -> BodyLabel:
            lab = BodyLabel(text, status_card)
            lab.setStyleSheet("color:#9a9aa0;")
            sg.addWidget(lab, r, 0)
            return lab

        def val_label(r: int, text: str = "—") -> StrongBodyLabel:
            lab = StrongBodyLabel(text, status_card)
            sg.addWidget(lab, r, 1)
            return lab

        key_label(0, "当前界面")
        self.lb_primary = val_label(0)
        key_label(1, "基础界面")
        self.lb_underlying = val_label(1)
        key_label(2, "可信度")
        self.lb_conf = val_label(2)
        key_label(3, "识别成功")
        self.lb_known = val_label(3)
        key_label(4, "额外提示")
        self.lb_overlays = val_label(4)
        key_label(5, "操作依据")
        self.lb_source = val_label(5)
        key_label(6, "最近动作")
        self.lb_action = val_label(6)
        key_label(7, "动作原因")
        self.lb_reason = val_label(7)
        key_label(8, "识别耗时")
        self.lb_elapsed = val_label(8)
        key_label(9, "安全拒绝")
        self.lb_refusals = val_label(9, "0 次")
        self.lb_refusals.setToolTip("同名控件歧义而拒绝点击的次数（硬线相关）")
        sg.setColumnStretch(1, 1)
        right.addWidget(status_card)

        # 三路证据条
        ev_card = CardWidget(self.body)
        ev = QGridLayout(ev_card)
        ev.setContentsMargins(14, 12, 14, 12)
        self.evidence: dict[str, tuple[ProgressBar, BodyLabel]] = {}
        for i, (name, zh) in enumerate((("template", "图案匹配"), ("ocr", "文字识别"), ("nn", "神经网络"))):
            ev.addWidget(BodyLabel(zh, ev_card), i, 0)
            bar = ProgressBar(ev_card)
            bar.setRange(0, 100)
            bar.setValue(0)
            ev.addWidget(bar, i, 1)
            num = BodyLabel("0.00", ev_card)
            ev.addWidget(num, i, 2)
            self.evidence[name] = (bar, num)
        ev.setColumnStretch(1, 1)
        right.addWidget(ev_card)

        # 置信度总条 + 候选
        cand_card = CardWidget(self.body)
        cv = QVBoxLayout(cand_card)
        cv.setContentsMargins(14, 10, 14, 10)
        cv.addWidget(SubtitleLabel("可能界面", cand_card))
        self.cand_list = QVBoxLayout()
        self.cand_rows: list[tuple[BodyLabel, ProgressBar, BodyLabel]] = []
        for _ in range(4):
            row = QHBoxLayout()
            name = BodyLabel("", cand_card)
            bar = ProgressBar(cand_card)
            bar.setRange(0, 100)
            bar.setFixedWidth(160)
            num = BodyLabel("", cand_card)
            row.addWidget(name, 1)
            row.addWidget(bar)
            row.addWidget(num)
            holder = QWidget(cand_card)
            holder.setLayout(row)
            self.cand_list.addWidget(holder)
            self.cand_rows.append((name, bar, num))
        cv.addLayout(self.cand_list)
        right.addWidget(cand_card)

        top.addLayout(right, stretch=2)
        self.add_layout(top)

        # --- 下：步骤日志表 --- #
        self.add_widget(SubtitleLabel("运行记录", self.body))
        self.table = TableWidget(self.body)
        self.table.setColumnCount(len(STEP_COLS))
        self.table.setRowCount(0)
        self.table.setHorizontalHeaderLabels(list(STEP_COLS))
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(TableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(TableWidget.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setMinimumHeight(220)
        self.add_widget(self.table)
        self.finish()

    def _open_practice(self) -> None:
        window = self.window()
        if not hasattr(window, "switch_to_index"):
            return
        window.switch_to_index(1)
        tasks = getattr(window, "tasks", None)
        if tasks is not None:
            tasks.mode_combo.setCurrentIndex(0)

    def _open_diagnostic(self) -> None:
        window = self.window()
        if hasattr(window, "switch_to_index"):
            window.switch_to_index(2)

    def _open_settings(self) -> None:
        window = self.window()
        if hasattr(window, "switch_to_index"):
            window.switch_to_index(6)

    def _connect(self, bridge: BusBridge) -> None:
        bridge.screen.connect(self._on_screen)
        bridge.action.connect(self._on_action)
        bridge.step.connect(self._on_step)
        bridge.engine.connect(self._on_engine)
        bridge.control_refused.connect(self._on_control_refused)

    # ------------------------------------------------------------------ #
    def _on_control_refused(self, data: dict) -> None:
        """同名控件歧义导致的拒绝点击（硬线相关）——工作台也要看得见。"""
        count = int(data.get("refusals") or 0)
        if count <= 0:
            return
        reason = str(data.get("last_reason") or "")
        self.lb_refusals.setText(f"{count} 次")
        self.lb_refusals.setToolTip(reason or "同名控件歧义，未点击")

    # ------------------------------------------------------------------ #
    def _refresh_preview(self) -> None:
        # 真实模式下引擎运行期间不抓取：capture 设备由引擎线程独占（见 ctx.preview_frame 注释）
        if self.ctx.mode == "real" and self.ctx.engine_running:
            self.preview_hint.setText("游戏运行中：画面由任务线程使用，首页预览暂停")
            return
        img = self.ctx.preview_frame()
        if img is None:
            return
        pix = QPixmap.fromImage(bgr_to_qimage(img)).scaled(
            self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.preview.setPixmap(pix)
        truth = ""
        if self.ctx.env is not None:
            try:
                truth = f"练习环境实际界面：{self.ctx.env.screen_id}"
            except Exception:  # noqa: BLE001
                truth = ""
        state = {"running": "引擎运行中", "paused": "已暂停", "stopping": "停止中"}.get(
            self._engine_state, "空闲")
        scenario = SCENARIO_NAMES.get(str(self.ctx.scenario), str(self.ctx.scenario))
        self.preview_hint.setText(f"{state}｜练习场景：{scenario}｜{truth}"
                                  if self.ctx.env is not None else f"{state}")

    def _on_engine(self, data: dict[str, Any]) -> None:
        self._engine_state = str(data.get("state", "idle"))

    def _on_screen(self, data: dict[str, Any]) -> None:
        overlays = data.get("overlays") or []
        base = str(data.get("screen_id", "—"))
        # Ev.SCREEN 发布的是底层界面；主界面口径与 ScreenEstimate.primary 一致：叠加层优先
        primary = str(max(overlays, key=lambda x: x[1])[0]) if overlays else base
        self.lb_primary.setText(primary)
        self.lb_underlying.setText(base)
        conf = float(data.get("confidence", 0.0))
        self.lb_conf.setText(f"{conf:.3f}")
        self.lb_known.setText("是" if data.get("known") else "否（需要人工确认）")
        self.lb_overlays.setText(short(overlays) if overlays else "无")
        src = data.get("sources") or {}
        for name, (bar, num) in self.evidence.items():
            v = float(src.get(name, 0.0) or 0.0)
            bar.setValue(int(round(min(1.0, max(0.0, v)) * 100)))
            num.setText(f"{v:.2f}")
        cands = data.get("candidates") or []
        for i, (name, bar, num) in enumerate(self.cand_rows):
            if i < len(cands):
                sid, score = cands[i]
                name.setText(str(sid))
                bar.setValue(int(round(float(score) * 100)))
                num.setText(f"{float(score):.3f}")
            else:
                name.setText("")
                bar.setValue(0)
                num.setText("")

    def _on_action(self, data: dict[str, Any]) -> None:
        self.lb_source.setText(str(data.get("source", "—")))
        self.lb_action.setText(short(data.get("describe", "—"), 40))
        self.lb_reason.setText(short(data.get("reason", "—"), 44))

    def _on_step(self, data: dict[str, Any]) -> None:
        elapsed = data.get("elapsed_ms") or {}
        el = " ".join(f"{k}:{v:.0f}" for k, v in list(elapsed.items())[:4])
        cells = (str(data.get("index", "")), fmt_ts(data.get("timestamp")),
                 str(data.get("screen_id", "")), f"{float(data.get('confidence', 0)):.3f}",
                 "是" if data.get("known") else "否",
                 short(data.get("action", ""), 26), str(data.get("decision_source", "")),
                 f"{float(data.get('reward', 0)):.3f}", el, short(data.get("reason", ""), 50))
        self.table.insertRow(0)
        for c, text in enumerate(cells):
            item = QTableWidgetItem(text)
            item.setToolTip(text)
            self.table.setItem(0, c, item)
        while self.table.rowCount() > MAX_STEP_ROWS:
            self.table.removeRow(self.table.rowCount() - 1)
