"""设置页：截图/安全/日志配置草稿，统一保存或撤销。"""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtWidgets import QHBoxLayout, QFormLayout, QVBoxLayout, QWidget
from qfluentwidgets import (BodyLabel, CaptionLabel, CardWidget, ComboBox, DoubleSpinBox,
                            LineEdit, PrimaryPushButton, PushButton, SpinBox, SubtitleLabel,
                            SwitchButton)

from astralpilot.gui.bridge import BusBridge
from astralpilot.gui.context import GuiContext
from astralpilot.gui.pages import PageBase
from astralpilot.gui.utils import short

CAPTURE_BACKENDS = ("auto", "mss", "printwindow", "replay", "synthetic")
CAPTURE_BACKEND_NAMES = {
    "auto": "自动选择",
    "mss": "屏幕捕获",
    "printwindow": "窗口捕获",
    "replay": "图片回放",
    "synthetic": "合成练习",
}
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
LOG_LEVEL_NAMES = {
    "DEBUG": "详细调试",
    "INFO": "常规信息",
    "WARNING": "仅警告",
    "ERROR": "仅错误",
}
GUARD_REASON_NAMES = {
    "human active": "检测到人工操作",
    "game not foreground": "游戏不在前台",
    "session locked": "会话已锁定",
    "guard unavailable": "安全保护不可用",
}


class SettingsPage(PageBase):
    """设置编辑先进入草稿，统一保存或撤销后再写回 cfg。"""

    def __init__(self, ctx: GuiContext, bridge: BusBridge, parent: QWidget | None = None) -> None:
        super().__init__("设置", parent)
        self.ctx = ctx
        self.setObjectName("settingsPage")
        self._dirty = False
        self._loading = False
        self._saved_values: dict[str, Any] = {}
        cfg = ctx.cfg
        self._build_capture(cfg)
        self._build_preflight(cfg)
        self._build_safety(cfg)
        self._build_app(cfg)
        self._build_guard_card()
        self._saved_values = self._collect_values()
        self.cap_backend.currentIndexChanged.connect(self._mark_dirty)
        self.cap_bg.checkedChanged.connect(self._mark_dirty)
        self.cap_fps.valueChanged.connect(self._mark_dirty)
        self.preflight_wait.valueChanged.connect(self._mark_dirty)
        self.preflight_interval.valueChanged.connect(self._mark_dirty)
        self.preflight_attempts.valueChanged.connect(self._mark_dirty)
        self.guard_enabled.checkedChanged.connect(self._mark_dirty)
        self.guard_grace.valueChanged.connect(self._mark_dirty)
        self.require_fg.checkedChanged.connect(self._mark_dirty)
        self.log_level.currentIndexChanged.connect(self._mark_dirty)
        row = QHBoxLayout()
        self.btn_revert = PushButton("撤销修改", self.body)
        self.btn_revert.clicked.connect(self._revert)
        self.btn_save = PrimaryPushButton("保存设置", self.body)
        self.btn_save.clicked.connect(self._save)
        row.addWidget(self.btn_revert)
        row.addWidget(self.btn_save)
        self.save_hint = CaptionLabel("", self.body)
        row.addWidget(self.save_hint, 1)
        self.add_layout(row)
        self._update_save_state("尚未修改设置")
        self.finish()

    # ------------------------------------------------------------------ #
    def _card(self, title: str) -> tuple[CardWidget, QFormLayout]:
        card = CardWidget(self.body)
        outer = QVBoxLayout(card)
        outer.setContentsMargins(14, 10, 14, 10)
        outer.addWidget(SubtitleLabel(title, card))
        form = QFormLayout()
        form.setHorizontalSpacing(16)
        outer.addLayout(form)
        self.add_widget(card)
        return card, form

    def _build_capture(self, cfg: Any) -> None:
        card, form = self._card("画面捕获")
        self.cap_backend = ComboBox(card)
        for backend in CAPTURE_BACKENDS:
            self.cap_backend.addItem(CAPTURE_BACKEND_NAMES[backend])
            self.cap_backend.setItemData(self.cap_backend.count() - 1, backend)
        index = self.cap_backend.findData(str(cfg.get("capture.backend", "auto")))
        self.cap_backend.setCurrentIndex(index if index >= 0 else 0)
        form.addRow("捕获方式", self.cap_backend)
        self.cap_bg = SwitchButton(card)
        self.cap_bg.setChecked(bool(cfg.get("capture.background", False)))
        self.cap_bg.setOnText("开")
        self.cap_bg.setOffText("关")
        form.addRow("后台截图（窗口被遮挡时也可获取）", self.cap_bg)
        self.cap_fps = SpinBox(card)
        self.cap_fps.setRange(1, 120)
        self.cap_fps.setValue(int(cfg.get("capture.fps_limit", 15)))
        form.addRow("每秒最多截图", self.cap_fps)

    def _build_preflight(self, cfg: Any) -> None:
        card, form = self._card("只读预检")
        self.preflight_wait = DoubleSpinBox(card)
        self.preflight_wait.setRange(0.0, 60.0)
        self.preflight_wait.setDecimals(1)
        self.preflight_wait.setSingleStep(0.5)
        self.preflight_wait.setSuffix(" 秒")
        self.preflight_wait.setValue(float(cfg.get("game.preflight_wait_seconds", 5.0)))
        form.addRow("等待游戏窗口出现的最长时间", self.preflight_wait)
        self.preflight_interval = DoubleSpinBox(card)
        self.preflight_interval.setRange(0.1, 10.0)
        self.preflight_interval.setDecimals(1)
        self.preflight_interval.setSingleStep(0.1)
        self.preflight_interval.setSuffix(" 秒")
        self.preflight_interval.setValue(float(cfg.get("game.preflight_interval_seconds", 0.5)))
        form.addRow("两次窗口检查之间的间隔", self.preflight_interval)
        self.preflight_attempts = SpinBox(card)
        self.preflight_attempts.setRange(1, 10)
        self.preflight_attempts.setValue(int(cfg.get("game.preflight_capture_attempts", 3)))
        form.addRow("抓帧失败时最多尝试次数", self.preflight_attempts)

    def _build_safety(self, cfg: Any) -> None:
        card, form = self._card("安全保护")
        self.guard_enabled = SwitchButton(card)
        self.guard_enabled.setChecked(bool(cfg.get("safety.guard_enabled", True)))
        self.guard_enabled.setOnText("开")
        self.guard_enabled.setOffText("关")
        form.addRow("检测到人工操作时自动让出控制", self.guard_enabled)
        self.guard_grace = DoubleSpinBox(card)
        self.guard_grace.setRange(0.0, 60.0)
        self.guard_grace.setDecimals(1)
        self.guard_grace.setValue(float(cfg.get("safety.guard_grace_seconds", 2.5)))
        form.addRow("人工操作后等待时间（秒）", self.guard_grace)
        self.require_fg = SwitchButton(card)
        self.require_fg.setChecked(bool(cfg.get("safety.require_foreground", True)))
        self.require_fg.setOnText("开")
        self.require_fg.setOffText("关")
        form.addRow("仅在游戏前台时操作", self.require_fg)
        stop_key = LineEdit(card)
        stop_key.setText(str(cfg.get("safety.emergency_stop_hotkey", "f12")))
        stop_key.setReadOnly(True)
        form.addRow("急停快捷键（只读）", stop_key)
        pause_key = LineEdit(card)
        pause_key.setText(str(cfg.get("safety.pause_hotkey", "f11")))
        pause_key.setReadOnly(True)
        form.addRow("暂停热键（只读）", pause_key)

    def _build_app(self, cfg: Any) -> None:
        card, form = self._card("程序设置")
        self.log_level = ComboBox(card)
        for level in LOG_LEVELS:
            self.log_level.addItem(LOG_LEVEL_NAMES[level])
            self.log_level.setItemData(self.log_level.count() - 1, level)
        index = self.log_level.findData(str(cfg.get("app.log_level", "INFO")).upper())
        self.log_level.setCurrentIndex(index if index >= 0 else 1)
        form.addRow("日志详细程度", self.log_level)

    def _build_guard_card(self) -> None:
        card, form = self._card("安全保护状态")
        self.guard_label = BodyLabel("安全保护尚未启用（游戏模式运行后显示）", card)
        self.guard_label.setWordWrap(True)
        form.addRow(self.guard_label)
        self.btn_guard = PushButton("刷新安全状态", card)
        self.btn_guard.clicked.connect(self.refresh_guard)
        row = QHBoxLayout()
        row.addWidget(self.btn_guard)
        row.addStretch(1)
        form.addRow(row)

    # ------------------------------------------------------------------ #
    def refresh_guard(self) -> None:
        g = self.ctx.guard
        if g is None:
            self.guard_label.setText("安全保护尚未启用（练习模式没有真实游戏窗口）")
            return
        try:
            rep: dict[str, Any] = g.report()
        except Exception as e:  # noqa: BLE001
            self.guard_label.setText(f"安全状态读取失败：{short(e, 100)}")
            return
        reason = GUARD_REASON_NAMES.get(str(rep.get("last_reason", "")), rep.get("last_reason", ""))
        self.guard_label.setText(
            f"保护={'开启' if rep.get('enabled') else '关闭'}｜"
            f"等待={rep.get('grace_seconds')}秒｜"
            f"要求前台={'是' if rep.get('require_foreground') else '否'}｜"
            f"检测到人工={'是' if rep.get('human_active') else '否'}｜"
            f"游戏前台={'是' if rep.get('game_in_foreground') else '否'}｜"
            f"让出次数={rep.get('yields', '—')}｜最近原因={short(reason, 60)}")

    def _collect_values(self) -> dict[str, Any]:
        return {
            "capture.backend": str(self.cap_backend.currentData()),
            "capture.background": self.guard_checked(self.cap_bg),
            "capture.fps_limit": self.cap_fps.value(),
            "game.preflight_wait_seconds": self.preflight_wait.value(),
            "game.preflight_interval_seconds": self.preflight_interval.value(),
            "game.preflight_capture_attempts": self.preflight_attempts.value(),
            "safety.guard_enabled": self.guard_checked(self.guard_enabled),
            "safety.guard_grace_seconds": self.guard_grace.value(),
            "safety.require_foreground": self.guard_checked(self.require_fg),
            "app.log_level": str(self.log_level.currentData()),
        }

    def _apply_values(self, values: dict[str, Any]) -> None:
        for key, value in values.items():
            self.ctx.cfg.set(key, value)

    def _load_values(self, values: dict[str, Any]) -> None:
        self._loading = True
        try:
            self.cap_backend.setCurrentIndex(self.cap_backend.findData(str(values["capture.backend"])))
            self.cap_bg.setChecked(bool(values["capture.background"]))
            self.cap_fps.setValue(int(values["capture.fps_limit"]))
            self.preflight_wait.setValue(float(values["game.preflight_wait_seconds"]))
            self.preflight_interval.setValue(float(values["game.preflight_interval_seconds"]))
            self.preflight_attempts.setValue(int(values["game.preflight_capture_attempts"]))
            self.guard_enabled.setChecked(bool(values["safety.guard_enabled"]))
            self.guard_grace.setValue(float(values["safety.guard_grace_seconds"]))
            self.require_fg.setChecked(bool(values["safety.require_foreground"]))
            self.log_level.setCurrentIndex(self.log_level.findData(str(values["app.log_level"])))
        finally:
            self._loading = False

    @staticmethod
    def _apply_log_level(level: str) -> None:
        logging.getLogger("astralpilot").setLevel(getattr(logging, level, logging.INFO))

    def _mark_dirty(self, *_args) -> None:
        if self._loading:
            return
        dirty = self._collect_values() != self._saved_values
        self._update_save_state(
            "有未保存的修改，点击“保存设置”后生效" if dirty else "设置与已保存内容一致",
            dirty=dirty,
        )

    def _update_save_state(self, message: str, *, dirty: bool = False, failed: bool = False) -> None:
        self._dirty = dirty
        self.btn_save.setEnabled(dirty)
        self.btn_revert.setEnabled(dirty)
        self.save_hint.setText(message)
        color = "#f5c76a" if dirty else ("#e06c75" if failed else "")
        self.save_hint.setStyleSheet(f"color:{color};" if color else "")

    def _revert(self) -> None:
        if not self._dirty:
            return
        self._load_values(self._saved_values)
        self._apply_values(self._saved_values)
        self._apply_log_level(str(self._saved_values["app.log_level"]))
        self._update_save_state("已撤销未保存的修改")

    def _save(self) -> None:
        if not self._dirty:
            self.save_hint.setText("没有需要保存的修改")
            return
        cfg = self.ctx.cfg
        values = self._collect_values()
        previous = {key: cfg.get(key) for key in values}
        self._apply_values(values)
        try:
            p = cfg.save()
        except OSError as e:
            self._apply_values(previous)
            self._apply_log_level(str(previous["app.log_level"]))
            self._update_save_state(f"保存失败：{e}（修改仍保留）", dirty=True, failed=True)
            return
        self._apply_log_level(str(values["app.log_level"]))
        self._saved_values = values
        self._update_save_state(f"设置已保存到 {p}")

    @staticmethod
    def guard_checked(w: SwitchButton) -> bool:
        return bool(w.isChecked())
