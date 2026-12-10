"""G21：工作台（十页签）首页也要展示"安全拒绝"（BusBridge 的 control_refused 事件要有消费者）。"""
from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

pytest.importorskip("PySide6", reason="GUI extra is not installed")
pytest.importorskip("qfluentwidgets", reason="GUI extra is not installed")

from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from astralpilot.core.config import Config  # noqa: E402
from astralpilot.core.logger import Ev, EventBus  # noqa: E402
from astralpilot.gui.app import _register_cjk_fonts  # noqa: E402
from astralpilot.gui.bridge import BusBridge  # noqa: E402
from astralpilot.gui.pages.dashboard import DashboardPage  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _register_cjk_fonts()
    app.setFont(QFont("Microsoft YaHei", 10))
    yield app
    app.processEvents()


def test_dashboard_shows_control_refusal_count(qapp) -> None:
    bus = EventBus()
    bridge = BusBridge()
    bridge.subscribe_all(bus)
    ctx = SimpleNamespace(
        cfg=Config(),
        mode="mock",
        engine_running=False,
        preview_frame=lambda: None,
        env=None,
        scenario="daily",
    )
    page = DashboardPage(ctx, bridge)
    page.resize(1100, 800)
    page.show()
    qapp.processEvents()
    try:
        assert page.lb_refusals.text() == "0 次"
        bus.publish(Ev.CONTROL_REFUSED, refusals=4,
                   last_reason="前往 命中 2 个同名候选，但都不在期望位置",
                   screen_id="daily_training", task_id="daily")
        qapp.processEvents()
        assert "4 次" in page.lb_refusals.text()
        assert "期望位置" in page.lb_refusals.toolTip()
    finally:
        page.timer.stop()
        page.close()
        page.deleteLater()
        qapp.processEvents()
        bridge.unsubscribe_all()
