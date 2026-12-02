from __future__ import annotations

import logging
import os
from types import SimpleNamespace
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6", reason="GUI extra is not installed")
pytest.importorskip("qfluentwidgets", reason="GUI extra is not installed")

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from astralpilot.core.config import Config
from astralpilot.gui.app import _register_cjk_fonts
from astralpilot.gui.bridge import BusBridge
from astralpilot.gui.pages.settings import SettingsPage


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _register_cjk_fonts()
    app.setFont(QFont("Microsoft YaHei", 10))
    yield app
    app.quit()
    app.processEvents()


@pytest.fixture
def settings_page(qapp, tmp_path):
    cfg = Config({
        "capture": {"backend": "printwindow", "background": True, "fps_limit": 20},
        "safety": {"guard_enabled": True, "guard_grace_seconds": 2.5,
                   "require_foreground": True},
        "app": {"log_level": "WARNING"},
    }, path=tmp_path / "config.yaml")
    ctx = SimpleNamespace(cfg=cfg, guard=None)
    page = SettingsPage(ctx, BusBridge())
    page.resize(1100, 800)
    page.show()
    qapp.processEvents()
    yield page, cfg, tmp_path, qapp
    page.close()
    page.deleteLater()
    qapp.processEvents()


def test_settings_displays_chinese_and_saves_original_values(settings_page) -> None:
    page, cfg, root, _ = settings_page

    assert page.cap_backend.currentText() == "窗口捕获"
    assert page.cap_backend.currentData() == "printwindow"
    assert page.log_level.currentText() == "仅警告"
    assert page.log_level.currentData() == "WARNING"
    assert page.btn_save.text() == "保存设置"
    assert not page.btn_save.isEnabled()
    assert not page.btn_revert.isEnabled()
    assert page.save_hint.text() == "尚未修改设置"

    page.cap_backend.setCurrentIndex(page.cap_backend.findData("mss"))
    page.log_level.setCurrentIndex(page.log_level.findData("ERROR"))
    page.cap_fps.setValue(24)
    assert page._dirty is True
    assert page.btn_save.isEnabled()
    assert page.btn_revert.isEnabled()
    assert "未保存" in page.save_hint.text()
    assert cfg.get("capture.backend") == "printwindow"
    assert not (root / "config.yaml").exists()
    old_level = logging.getLogger("astralpilot").level
    try:
        page._save()
    finally:
        logging.getLogger("astralpilot").setLevel(old_level)

    saved = Config.load(root / "config.yaml")
    assert saved.get("capture.backend") == "mss"
    assert saved.get("capture.fps_limit") == 24
    assert saved.get("app.log_level") == "ERROR"
    assert cfg.get("capture.backend") == "mss"
    assert page.save_hint.text().startswith("设置已保存到")
    assert page._dirty is False
    assert not page.btn_save.isEnabled()
    assert not page.btn_revert.isEnabled()


def test_settings_preflight_parameters_draft_save_and_revert(settings_page) -> None:
    page, cfg, root, _ = settings_page
    assert page.preflight_wait.value() == 5.0
    assert page.preflight_interval.value() == 0.5
    assert page.preflight_attempts.value() == 3

    page.preflight_wait.setValue(2.5)
    page.preflight_interval.setValue(0.2)
    page.preflight_attempts.setValue(4)
    assert page._dirty is True
    assert cfg.get("game.preflight_wait_seconds") == 5.0
    assert cfg.get("game.preflight_interval_seconds") == 0.5
    assert cfg.get("game.preflight_capture_attempts") == 3
    assert not (root / "config.yaml").exists()

    page._revert()
    assert page.preflight_wait.value() == 5.0
    assert page.preflight_interval.value() == 0.5
    assert page.preflight_attempts.value() == 3
    assert page._dirty is False
    assert not (root / "config.yaml").exists()

    page.preflight_wait.setValue(2.5)
    page.preflight_interval.setValue(0.2)
    page.preflight_attempts.setValue(4)
    page._save()
    saved = Config.load(root / "config.yaml")
    assert saved.get("game.preflight_wait_seconds") == 2.5
    assert saved.get("game.preflight_interval_seconds") == 0.2
    assert saved.get("game.preflight_capture_attempts") == 4
    assert page._dirty is False


def test_settings_revert_restores_values_without_writing(settings_page) -> None:
    page, cfg, root, _ = settings_page
    page.cap_backend.setCurrentIndex(page.cap_backend.findData("mss"))
    page.cap_fps.setValue(24)
    page.guard_grace.setValue(4.5)

    page._revert()

    assert page.cap_backend.currentData() == "printwindow"
    assert page.cap_fps.value() == 20
    assert page.guard_grace.value() == 2.5
    assert cfg.get("capture.backend") == "printwindow"
    assert cfg.get("capture.fps_limit") == 20
    assert not (root / "config.yaml").exists()
    assert page._dirty is False
    assert page.save_hint.text() == "已撤销未保存的修改"


def test_settings_returning_to_saved_values_clears_dirty_state(settings_page) -> None:
    page, _, _, _ = settings_page
    page.cap_fps.setValue(24)
    assert page._dirty is True

    page.cap_fps.setValue(20)

    assert page._dirty is False
    assert not page.btn_save.isEnabled()
    assert page.save_hint.text() == "设置与已保存内容一致"


def test_settings_save_failure_keeps_draft_and_restores_memory(settings_page, monkeypatch) -> None:
    page, cfg, root, _ = settings_page
    page.cap_backend.setCurrentIndex(page.cap_backend.findData("mss"))
    page.cap_fps.setValue(24)
    page.preflight_wait.setValue(2.5)
    page.preflight_interval.setValue(0.2)
    page.preflight_attempts.setValue(4)
    monkeypatch.setattr(cfg, "save", Mock(side_effect=OSError("disk full")))

    page._save()

    assert page._dirty is True
    assert page.btn_save.isEnabled()
    assert page.btn_revert.isEnabled()
    assert "保存失败：disk full" in page.save_hint.text()
    assert page.cap_backend.currentData() == "mss"
    assert page.cap_fps.value() == 24
    assert cfg.get("capture.backend") == "printwindow"
    assert cfg.get("capture.fps_limit") == 20
    assert cfg.get("game.preflight_wait_seconds") == 5.0
    assert cfg.get("game.preflight_interval_seconds") == 0.5
    assert cfg.get("game.preflight_capture_attempts") == 3
    assert not (root / "config.yaml").exists()


def test_settings_save_without_changes_does_not_create_file(settings_page) -> None:
    page, _, root, _ = settings_page

    page._save()

    assert page.save_hint.text() == "没有需要保存的修改"
    assert not (root / "config.yaml").exists()


def test_settings_guard_unavailable_message_is_plain_chinese(settings_page) -> None:
    page, _, _, _ = settings_page

    page.refresh_guard()

    assert page.guard_label.text() == "安全保护尚未启用（练习模式没有真实游戏窗口）"
    assert page.btn_guard.text() == "刷新安全状态"


def test_settings_guard_report_uses_plain_chinese(settings_page) -> None:
    page, _, _, _ = settings_page
    page.ctx.guard = SimpleNamespace(report=lambda: {
        "enabled": True,
        "grace_seconds": 2.5,
        "require_foreground": True,
        "human_active": True,
        "game_in_foreground": False,
        "yields": 3,
        "last_reason": "human active",
    })

    page.refresh_guard()

    text = page.guard_label.text()
    assert "保护=开启" in text
    assert "等待=2.5秒" in text
    assert "检测到人工=是" in text
    assert "游戏前台=否" in text
    assert "最近原因=检测到人工操作" in text
