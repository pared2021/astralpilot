"""主窗口：FluentWindow + 十个页签 + 事件/日志桥的生命周期管理。"""

from __future__ import annotations

import logging
import os

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication
from qfluentwidgets import FluentIcon as FIF
from qfluentwidgets import FluentWindow, NavigationItemPosition, Theme, setTheme

from astralpilot.core.logger import GLOBAL_BUS, get_logger, setup_logger
from astralpilot.gui.bridge import BusBridge, LogBridge
from astralpilot.gui.context import GuiContext
from astralpilot.gui.pages.audited_candidates import AuditedCandidatesPage
from astralpilot.gui.pages.dashboard import DashboardPage
from astralpilot.gui.pages.diagnostic import DiagnosticPage
from astralpilot.gui.pages.experience import ExperiencePage
from astralpilot.gui.pages.labeling import LabelingPage
from astralpilot.gui.pages.logpage import LogPage
from astralpilot.gui.pages.model import ModelPage
from astralpilot.gui.pages.settings import SettingsPage
from astralpilot.gui.pages.target_capture import TargetCapturePage
from astralpilot.gui.pages.tasks import TasksPage

log = get_logger("gui")


class AstralWindow(FluentWindow):
    """星穹领航主窗口。

    线程纪律：EventBus 订阅回调跑在发布线程里，全部通过 BusBridge 的 Qt Signal
    （QueuedConnection）转发回主线程；页面只连接 Signal，不直接接触总线。
    closeEvent 里统一退订、停线程、停定时器。
    """

    def __init__(self, ctx: GuiContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.bridge = BusBridge(self)
        self.bridge.subscribe_all(GLOBAL_BUS)
        self.log_bridge = LogBridge("astralpilot", self)
        self.log_bridge.attach()

        self.dashboard = DashboardPage(ctx, self.bridge, self)
        self.tasks = TasksPage(ctx, self.bridge, self)
        self.diagnostic = DiagnosticPage(ctx, self)
        self.model = ModelPage(ctx, self.bridge, self)
        self.labeling = LabelingPage(ctx, self.bridge, self)
        self.experience = ExperiencePage(ctx, self.bridge, self)
        self.settings = SettingsPage(ctx, self.bridge, self)
        self.logpage = LogPage(ctx, self.bridge, self.log_bridge, self)
        self.target_capture = TargetCapturePage(ctx, self)
        self.audited_candidates = AuditedCandidatesPage(ctx, self)
        self.diagnostic.preflight_analysis_done.connect(self.tasks._on_preflight_diagnostic_done)
        self.diagnostic.preflight_analysis_failed.connect(self.tasks._on_preflight_diagnostic_failed)

        self.addSubInterface(self.dashboard, FIF.HOME, "首页")
        self.addSubInterface(self.tasks, FIF.PLAY, "任务")
        self.addSubInterface(self.diagnostic, FIF.VIEW, "画面识别")
        self.addSubInterface(self.model, FIF.ROBOT, "AI 模型")
        self.addSubInterface(self.labeling, FIF.TAG, "待标注")
        self.addSubInterface(self.experience, FIF.HISTORY, "运行记录")
        self.addSubInterface(self.settings, FIF.SETTING, "设置")
        self.addSubInterface(self.logpage, FIF.DOCUMENT, "日志", NavigationItemPosition.BOTTOM)
        self.addSubInterface(self.target_capture, FIF.VIEW, "目标采集", NavigationItemPosition.BOTTOM)
        self.addSubInterface(self.audited_candidates, FIF.TAG, "候选复核", NavigationItemPosition.BOTTOM)

        # offscreen/小窗口事件序列下导航面板不会自动展开，显式固定为展开模式
        self.navigationInterface.setExpandWidth(180)
        self.navigationInterface.setCollapsible(False)
        self.navigationInterface.expand()

        w, h = ctx.cfg.get("gui.window_size", [1360, 860])
        self.resize(int(w), int(h))
        self.setWindowTitle(str(ctx.cfg.get("app.name", "星穹领航 AstralPilot")))

    # ------------------------------------------------------------------ #
    def switch_to_index(self, i: int) -> None:
        """按页签顺序切换（冒烟测试与脚本用）。"""
        pages = (self.dashboard, self.tasks, self.diagnostic, self.model,
                 self.labeling, self.experience, self.settings, self.logpage,
                 self.target_capture, self.audited_candidates)
        if 0 <= i < len(pages):
            self.switchTo(pages[i])

    def closeEvent(self, event) -> None:  # noqa: ANN001, N802
        # 1) 停止预览定时器
        try:
            self.dashboard.timer.stop()
        except Exception:  # noqa: BLE001
            pass
        # 2) 请求引擎停止并等待所有工作线程退出
        engine = self.ctx.engine
        task_worker = getattr(self.tasks, "worker", None)
        if task_worker is not None and task_worker.isRunning():
            task_worker.abort_chain()
            if engine is not None:
                engine.request_stop()
        step_worker = getattr(self.tasks, "step_worker", None)
        if step_worker is not None and step_worker.isRunning():
            step_worker.request_stop()
        target_capture_worker = getattr(self.target_capture, "capture_worker", None)
        if target_capture_worker is not None and target_capture_worker.isRunning():
            target_capture_worker.request_stop()
        target_observer_worker = getattr(self.target_capture, "observer_worker", None)
        if target_observer_worker is not None and target_observer_worker.isRunning():
            target_observer_worker.request_stop()
        workers = (
            task_worker,
            getattr(self.model, "info_worker", None),
            getattr(self.model, "iter_worker", None),
            getattr(self.tasks, "preflight_worker", None),
            step_worker,
            getattr(self.labeling, "preflight_worker", None),
            getattr(self.labeling, "checklist_worker", None),
            getattr(self.labeling, "coverage_worker", None),
            getattr(self.diagnostic, "worker", None),
            getattr(self.diagnostic, "capture_worker", None),
            getattr(self.diagnostic, "map_worker", None),
            target_capture_worker,
            getattr(self.target_capture, "preflight_worker", None),
            getattr(self.target_capture, "import_worker", None),
            getattr(self.target_capture, "user_import_worker", None),
            getattr(self.target_capture, "user_evaluation_worker", None),
            getattr(self.target_capture, "user_training_worker", None),
            target_observer_worker,
            getattr(self.audited_candidates, "load_worker", None),
            getattr(self.audited_candidates, "review_worker", None),
            getattr(self.audited_candidates, "import_worker", None),
            getattr(self.audited_candidates, "evaluation_worker", None),
        )
        for worker in workers:
            if worker is not None and worker.isRunning():
                timeout = 8000 if worker is task_worker else 3000
                if not worker.wait(timeout):
                    event.ignore()
                    return
        # 3) 退订事件与日志
        self.bridge.unsubscribe_all()
        self.log_bridge.detach()
        # 4) 释放后端资源
        self.ctx.shutdown()
        super().closeEvent(event)


def _register_cjk_fonts() -> None:
    """offscreen 平台插件不加载系统字体库（QFontDatabase.families() 为空），
    中文会渲染成方框；显式把微软雅黑注册为应用字体，真实/无头两种模式都受益。"""
    from pathlib import Path
    from PySide6.QtGui import QFontDatabase
    fonts_dir = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Fonts"
    for name in ("msyh.ttc", "msyhbd.ttc", "simhei.ttf"):
        p = fonts_dir / name
        if p.exists():
            QFontDatabase.addApplicationFont(str(p))


def _apply_dark_palette(app: QApplication) -> None:
    """qfluentwidgets 只给自己的控件换肤；原生 QTableWidget 表头、QTreeWidget、
    QPlainTextEdit 等仍走 QPalette。暗色主题下统一把调色板也调暗，避免黑字黑底。"""
    from PySide6.QtGui import QColor, QPalette
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(32, 32, 32))
    pal.setColor(QPalette.WindowText, QColor(238, 238, 238))
    pal.setColor(QPalette.Base, QColor(25, 25, 25))
    pal.setColor(QPalette.AlternateBase, QColor(37, 37, 37))
    pal.setColor(QPalette.Text, QColor(238, 238, 238))
    pal.setColor(QPalette.Button, QColor(45, 45, 48))
    pal.setColor(QPalette.ButtonText, QColor(238, 238, 238))
    pal.setColor(QPalette.Highlight, QColor(0, 120, 212))
    pal.setColor(QPalette.HighlightedText, QColor(255, 255, 255))
    pal.setColor(QPalette.ToolTipBase, QColor(45, 45, 48))
    pal.setColor(QPalette.ToolTipText, QColor(238, 238, 238))
    pal.setColor(QPalette.PlaceholderText, QColor(150, 150, 150))
    app.setPalette(pal)


def prepare_qapplication() -> QApplication:
    """创建/复用 QApplication：统一中文字体与暗色调色板。

    第一屏（astralpilot.gui.first_screen）与工作台共用同一套准备逻辑，
    避免两个窗口风格不一致，也保证 offscreen 冒烟下中文不渲染成方框。
    """
    app = QApplication.instance() or QApplication([])
    _register_cjk_fonts()
    app.setFont(QFont("Microsoft YaHei", 10))
    setTheme(Theme.DARK)
    _apply_dark_palette(app)
    return app


def create_app(ctx: GuiContext | None = None) -> tuple[QApplication, AstralWindow]:
    """创建 QApplication 与主窗口。中文渲染统一用微软雅黑。"""
    app = prepare_qapplication()
    ctx = ctx or GuiContext()
    setup_logger("astralpilot")
    level = str(ctx.cfg.get("app.log_level", "INFO")).upper()
    logging.getLogger("astralpilot").setLevel(getattr(logging, level, logging.INFO))
    window = AstralWindow(ctx)
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        # Mica 依赖 DWM；offscreen 下没有桌面合成器，背景会保持透明（截图全白），
        # 关掉后回落到主题纯色背景。
        window.setMicaEffectEnabled(False)
    return app, window


def run(ctx: GuiContext | None = None) -> int:
    """阻塞运行 GUI（真实入口用）。"""
    app, window = create_app(ctx)
    window.show()
    return app.exec()
