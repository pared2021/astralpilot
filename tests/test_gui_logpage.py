from __future__ import annotations

import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6", reason="GUI extra is not installed")
pytest.importorskip("qfluentwidgets", reason="GUI extra is not installed")

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from astralpilot.gui.app import _register_cjk_fonts
from astralpilot.gui.bridge import BusBridge, LogBridge
from astralpilot.gui.pages.logpage import LogPage


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _register_cjk_fonts()
    app.setFont(QFont("Microsoft YaHei", 10))
    yield app
    app.quit()
    app.processEvents()


@pytest.fixture
def log_page(qapp):
    bridge = BusBridge()
    log_bridge = LogBridge()
    page = LogPage(SimpleNamespace(), bridge, log_bridge)
    page.resize(1100, 800)
    page.show()
    qapp.processEvents()
    yield page, qapp
    page.close()
    page.deleteLater()
    qapp.processEvents()


def test_log_levels_use_plain_chinese_and_keep_raw_records(log_page) -> None:
    page, _ = log_page
    page._append("INFO", "普通信息")
    page._append("WARNING", "需要注意")
    page._append("ERROR", "发生错误")

    text = page.view.toPlainText()
    assert "[信息]" in text
    assert "[警告]" in text
    assert "[错误]" in text
    assert [record[0] for record in page._records] == ["INFO", "WARNING", "ERROR"]
    assert page.count_label.text() == "显示 3 条"


def test_warning_filter_rerenders_existing_records(log_page) -> None:
    page, _ = log_page
    page._append("DEBUG", "调试细节")
    page._append("INFO", "普通信息")
    page._append("WARNING", "需要注意")
    page._append("ERROR", "发生错误")

    page.warnings_only.setChecked(True)

    text = page.view.toPlainText()
    assert "调试细节" not in text
    assert "普通信息" not in text
    assert "需要注意" in text
    assert "发生错误" in text
    assert page.count_label.text() == "显示 2 条"
    assert len(page._records) == 4

    page.warnings_only.setChecked(False)
    assert page.count_label.text() == "显示 4 条"
    assert "普通信息" in page.view.toPlainText()


def test_alert_warn_maps_to_chinese_warning(log_page) -> None:
    page, _ = log_page

    page._on_alert({"level": "warn", "message": "请检查设置"})

    assert "[警告]" in page.view.toPlainText()
    assert page._records[0][0] == "WARN"


def test_clear_resets_records_and_view(log_page) -> None:
    page, _ = log_page
    page._append("ERROR", "发生错误")

    page._clear()

    assert page._records == []
    assert page.view.toPlainText() == ""
    assert page.count_label.text() == "显示 0 条"


def test_auto_follow_keeps_latest_log_visible(log_page) -> None:
    page, app = log_page
    for index in range(80):
        page._append("INFO", f"日志 {index:03d}")
    app.processEvents()

    scrollbar = page.view.verticalScrollBar()
    assert scrollbar.maximum() > 0
    assert scrollbar.value() == scrollbar.maximum()
    assert page.follow_status.text() == "自动滚动中"
    assert not page.btn_latest.isEnabled()


def test_scrolling_up_pauses_follow_and_new_logs_keep_position(log_page) -> None:
    page, app = log_page
    for index in range(80):
        page._append("INFO", f"日志 {index:03d}")
    app.processEvents()
    scrollbar = page.view.verticalScrollBar()
    scrollbar.setValue(0)
    app.processEvents()

    assert page._paused_by_user is True
    assert page.follow_status.text() == "已暂停，正在回看"
    assert page.btn_latest.isEnabled()
    previous = scrollbar.value()
    page._append("ERROR", "新增错误日志")
    app.processEvents()

    assert scrollbar.value() == previous
    assert page.count_label.text() == "显示 81 条"
    assert "新增错误日志" in page.view.toPlainText()


def test_latest_button_and_manual_bottom_resume_follow(log_page) -> None:
    page, app = log_page
    for index in range(80):
        page._append("INFO", f"日志 {index:03d}")
    app.processEvents()
    scrollbar = page.view.verticalScrollBar()
    scrollbar.setValue(0)
    app.processEvents()

    QTest.mouseClick(page.btn_latest, Qt.LeftButton)
    app.processEvents()
    assert scrollbar.value() == scrollbar.maximum()
    assert page.follow_status.text() == "自动滚动中"

    scrollbar.setValue(0)
    app.processEvents()
    assert page._paused_by_user is True
    scrollbar.setValue(scrollbar.maximum())
    app.processEvents()
    assert page._paused_by_user is False
    assert page.follow_status.text() == "自动滚动中"


def test_auto_follow_switch_disables_and_restores_follow(log_page) -> None:
    page, app = log_page
    for index in range(80):
        page._append("INFO", f"日志 {index:03d}")
    app.processEvents()
    scrollbar = page.view.verticalScrollBar()

    page.auto_follow.setChecked(False)
    app.processEvents()
    assert page.follow_status.text() == "自动滚动已关闭"
    previous = scrollbar.value()
    page._append("INFO", "关闭跟随后新增")
    app.processEvents()
    assert scrollbar.value() == previous

    page.auto_follow.setChecked(True)
    app.processEvents()
    assert scrollbar.value() == scrollbar.maximum()
    assert page.follow_status.text() == "自动滚动中"


def test_export_logs_respects_filter_and_keeps_page_state(log_page, tmp_path) -> None:
    page, _ = log_page
    page._append("INFO", "普通信息")
    page._append("WARNING", "需要注意")
    page._append("ERROR", "发生错误")
    page.warnings_only.setChecked(True)
    before_records = list(page._records)
    before_view = page.view.toPlainText()
    target = tmp_path / "filtered.log"

    report = page._export_logs(target)

    assert report is not None
    assert report["written"] == 2
    assert report["warnings_only"] is True
    content = target.read_text(encoding="utf-8")
    assert "[INFO]" not in content
    assert "[WARNING]" in content and "需要注意" in content
    assert "[ERROR]" in content and "发生错误" in content
    assert page._records == before_records
    assert page.view.toPlainText() == before_view
    assert page.warnings_only.isChecked() is True
    assert not target.with_suffix(".log.tmp").exists()
    assert "已导出 2 条" in page.export_hint.text()


def test_export_logs_preserves_full_text_and_hash(log_page, tmp_path) -> None:
    page, _ = log_page
    long_text = "完整日志内容" * 100
    page._append("INFO", long_text)
    page._append("ERROR", "第一行\n第二行")
    target = tmp_path / "all.log"

    report = page._export_logs(target)
    data = target.read_bytes()
    content = data.decode("utf-8")

    assert report["written"] == 2
    assert long_text in content
    assert "第一行\n第二行" in content
    assert report["bytes"] == len(data)
    assert report["sha256"] == hashlib.sha256(data).hexdigest()


def test_export_logs_empty_filter_does_not_write(log_page, tmp_path) -> None:
    page, _ = log_page
    page._append("INFO", "普通信息")
    page.warnings_only.setChecked(True)
    target = tmp_path / "empty.log"

    assert page._export_logs(target) is None

    assert not target.exists()
    assert page.last_export_report is None
    assert page.export_hint.text() == "当前筛选没有日志可导出"


def test_export_logs_failure_is_visible_and_cleans_temp(log_page, tmp_path) -> None:
    page, _ = log_page
    page._append("ERROR", "发生错误")
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    target = blocker / "export.log"

    assert page._export_logs(target) is None

    assert page.last_export_report is None
    assert "导出失败" in page.export_hint.text()
    assert not target.exists()
    assert not target.with_name(target.name + ".tmp").exists()


def test_export_button_uses_default_directory(log_page, tmp_path, monkeypatch) -> None:
    page, app = log_page
    page._append("WARNING", "按钮导出测试")
    monkeypatch.setattr("astralpilot.core.config.resolve", lambda value: tmp_path / value)

    QTest.mouseClick(page.btn_export, Qt.LeftButton)
    app.processEvents()

    report = page.last_export_report
    assert report is not None
    assert report["written"] == 1
    assert Path(report["path"]).exists()
    assert "按钮导出测试" in Path(report["path"]).read_text(encoding="utf-8")
