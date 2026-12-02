from __future__ import annotations

import os
from types import SimpleNamespace
from unittest.mock import Mock, call

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6", reason="GUI extra is not installed")
pytest.importorskip("qfluentwidgets", reason="GUI extra is not installed")

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from astralpilot.core.config import Config
from astralpilot.gui.app import _register_cjk_fonts
from astralpilot.gui.bridge import BusBridge
from astralpilot.gui.pages.dashboard import DashboardPage


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _register_cjk_fonts()
    app.setFont(QFont("Microsoft YaHei", 10))
    yield app
    app.quit()
    app.processEvents()


@pytest.fixture
def dashboard_page(qapp):
    ctx = SimpleNamespace(
        cfg=Config(),
        mode="mock",
        engine_running=False,
        preview_frame=lambda: None,
        env=None,
        scenario="daily",
    )
    page = DashboardPage(ctx, BusBridge())
    page.resize(1100, 800)
    page.show()
    qapp.processEvents()
    yield page, qapp
    page.timer.stop()
    page.close()
    page.deleteLater()
    qapp.processEvents()


def test_dashboard_shows_plain_language_guide_and_headers(dashboard_page) -> None:
    page, _ = dashboard_page

    assert "先在练习模式熟悉流程" in page.guide_label.text()
    assert page.btn_practice.text() == "去练习"
    assert page.btn_diagnostic.text() == "识别一张画面"
    assert page.btn_settings.text() == "打开设置"
    assert page.table.horizontalHeaderItem(0).text() == "步"
    assert page.table.horizontalHeaderItem(4).text() == "识别成功"
    assert page.table.horizontalHeaderItem(6).text() == "操作依据"


def test_dashboard_shortcuts_switch_pages_and_select_practice(
    dashboard_page, monkeypatch,
) -> None:
    page, app = dashboard_page
    tasks = SimpleNamespace(mode_combo=Mock())
    window = SimpleNamespace(switch_to_index=Mock(), tasks=tasks)
    monkeypatch.setattr(page, "window", lambda: window)

    QTest.mouseClick(page.btn_practice, Qt.LeftButton)
    QTest.mouseClick(page.btn_diagnostic, Qt.LeftButton)
    QTest.mouseClick(page.btn_settings, Qt.LeftButton)
    for _ in range(4):
        app.processEvents()

    assert window.switch_to_index.call_args_list == [call(1), call(2), call(6)]
    tasks.mode_combo.setCurrentIndex.assert_called_once_with(0)


def test_dashboard_screen_status_uses_plain_chinese(dashboard_page) -> None:
    page, _ = dashboard_page
    page._on_screen({
        "screen_id": "world",
        "confidence": 0.91,
        "known": False,
        "overlays": [["interact_prompt", 0.88]],
        "sources": {"template": 0.8, "ocr": 0.6, "nn": 0.4},
        "candidates": [["world", 0.91], ["interact_prompt", 0.88]],
    })

    assert page.lb_primary.text() == "interact_prompt"
    assert page.lb_underlying.text() == "world"
    assert page.lb_conf.text() == "0.910"
    assert page.lb_known.text() == "否（需要人工确认）"
    assert page.cand_rows[0][0].text() == "world"
