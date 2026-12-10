"""G18：安全侧的"歧义拒绝"必须在第一屏与审计里可见（不能只躺在日志里）。"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

pytest.importorskip("PySide6", reason="GUI extra is not installed")

from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import astralpilot.tasks.common as common  # noqa: E402
from astralpilot.gui import first_screen as fs  # noqa: E402
from astralpilot.gui.app import _register_cjk_fonts  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _register_cjk_fonts()
    app.setFont(QFont("Microsoft YaHei", 10))
    yield app


def test_ambiguity_stats_api_roundtrip() -> None:
    common.reset_ambiguity_stats()
    assert common.ambiguity_stats()["refusals"] == 0
    common.AMBIGUOUS_REFUSALS = 3
    common.LAST_REFUSAL_REASON = "测试"
    stats = common.ambiguity_stats()
    assert stats["refusals"] == 3
    assert stats["last_reason"] == "测试"
    common.reset_ambiguity_stats()
    assert common.ambiguity_stats()["refusals"] == 0


def test_first_screen_shows_the_refusal_row(qapp) -> None:
    win = fs.FirstScreenWindow(source=fs.WindowObservationSource(),
                               recognizer=fs.SceneRecognizer(),
                               audit_path=os.path.join(os.environ.get("TEMP", "."), "r18_audit.jsonl"))
    try:
        assert win.lb_refusals is not None
        assert "0 次" in win.lb_refusals.text()
        common.reset_ambiguity_stats()
        common.AMBIGUOUS_REFUSALS = 2
        common.LAST_REFUSAL_REASON = "前往 命中 3 个同名候选，但都不在期望位置"
        win._refresh_refusals()
        text = win.lb_refusals.text()
        assert "2 次" in text
        assert "不在期望位置" in text
    finally:
        common.reset_ambiguity_stats()
        win.close()


def test_first_screen_subscribes_to_control_refused_event(qapp, tmp_path) -> None:
    """真实执行路径的拒绝事件必须能进到第一屏（跨线程 → Qt Signal → 主线程更新）。"""
    from astralpilot.core.logger import Ev, GLOBAL_BUS

    win = fs.FirstScreenWindow(source=fs.WindowObservationSource(),
                               recognizer=fs.SceneRecognizer(),
                               audit_path=tmp_path / "audit.jsonl")
    try:
        GLOBAL_BUS.publish(Ev.CONTROL_REFUSED, refusals=3,
                           last_reason="前往 命中 2 个同名候选，但都不在期望位置",
                           screen_id="daily_training", task_id="daily")
        qapp.processEvents()
        text = win.lb_refusals.text()
        assert "3 次" in text, text
        assert "同名候选" in text, text
    finally:
        win.close()


def test_dryrun_result_carries_the_refusal_count(qapp) -> None:
    """dry-run 结果必须带上本轮的拒绝次数（审计与界面都读它）。"""
    from astralpilot.gui import task_dryrun

    common.reset_ambiguity_stats()
    common.AMBIGUOUS_REFUSALS = 5
    common.LAST_REFUSAL_REASON = "模拟拒绝"
    result = task_dryrun.run_task_dryrun("daily", max_steps=2)
    assert "ambiguity_refusals" in result
    assert "ambiguity_last_reason" in result
    # 读的是**本轮**的计数（每轮开始时清零）
    assert result["ambiguity_refusals"] == common.ambiguity_stats()["refusals"]
    assert isinstance(result["ambiguity_refusals"], int)
    common.reset_ambiguity_stats()
