"""第一屏行为测试（headless / offscreen）。

对应目标提示词第 2 节「产品验收（必须我能亲手执行）」：
1. 第一屏就是「左四入口 / 右状态+最近识别截图 / 底三按钮」；
2. 三个按钮各有响应：开始跑 dry-run、授权执行只提示不授权、急停 1 秒内停住；
3. 画面源失败时状态显示失败，而不是假装成功；
4. dry-run 全程不发送任何真实键鼠输入（门禁无授权、审计无 input_attempt）。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pytest  # noqa: E402

pytest.importorskip("PySide6", reason="GUI extra is not installed")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from astralpilot.action.authorization import AuthorizationGate, get_gate, set_gate  # noqa: E402
from astralpilot.gui import first_screen as fs  # noqa: E402
from astralpilot.gui.app import _register_cjk_fonts  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _register_cjk_fonts()
    app.setFont(QFont("Microsoft YaHei", 10))
    yield app
    app.quit()
    app.processEvents()


class FakeSource:
    """可控画面源：返回测试帧，或抛 ObservationError。"""

    def __init__(self, image=None, error=None):
        self.image = image
        self.error = error
        self.grabs = 0

    def grab(self):
        self.grabs += 1
        if self.error is not None:
            raise self.error
        return self.image, "测试画面源（非真实游戏画面）"

    def close(self):
        pass


class FakeRecognizer:
    """可控识别器：不加载模型，只回固定结论。"""

    def __init__(self, result=None, error=None):
        self.result = result or {
            "screen_id": "daily_training",
            "confidence": 0.93,
            "known": True,
            "sources": {"template": 0.95},
            "candidates": [["daily_training", 0.95]],
            "reason": "模板锚点命中",
            "perception_ms": {"template": 12.0},
            "elapsed_ms": 18.5,
        }
        self.error = error
        self.calls = 0

    def recognize(self, image, seq=0):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return dict(self.result)

    def graph(self):
        return SimpleNamespace(nodes={"daily_training": object(), "world": object(), "chest_reward": object()})


def _frame(color=(40, 60, 90), size=(320, 180)) -> np.ndarray:
    img = np.zeros((size[1], size[0], 3), dtype=np.uint8)
    img[:, :] = color
    return img


def _wait_until(qapp, predicate, timeout=6.0, interval=0.01) -> bool:
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(interval)
    qapp.processEvents()
    return bool(predicate())


@pytest.fixture
def window(qapp, tmp_path, monkeypatch):
    """窗口 + 隔离的门禁（审计写临时文件，不污染仓库）。"""
    monkeypatch.setattr(fs.QMessageBox, "warning", staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(fs.QMessageBox, "information", staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(fs.QMessageBox, "critical", staticmethod(lambda *a, **k: None))
    gate = AuthorizationGate(tmp_path / "auth_audit.jsonl")
    set_gate(gate)
    win = fs.FirstScreenWindow(source=FakeSource(_frame()), recognizer=FakeRecognizer(),
                               audit_path=tmp_path / "first_screen_audit.jsonl",
                               task_runner=lambda task_id: {
                                   "task_id": task_id, "verdict": "通过", "verdict_ok": True,
                                   "status": "success", "steps_done": 1, "steps_total": 1,
                                   "elapsed_ms": 1.0, "message": "", "conditions": [],
                                   "unmet": [], "metrics": {}, "environment": "synthetic",
                                   "real_input": False,
                               })
    win.resize(1180, 720)
    win.show()
    qapp.processEvents()
    yield win, tmp_path
    try:
        win.close()
    except Exception:  # noqa: BLE001
        pass
    qapp.processEvents()
    set_gate(None)


def _audit_events(path: Path) -> list[str]:
    if not path.is_file():
        return []
    return [json.loads(line)["event"] for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_first_screen_layout_has_four_entries_and_three_buttons(window, qapp) -> None:
    win, _tmp = window
    names = [btn.text() for btn in win.task_buttons.values()]
    assert names == ["每日任务", "主线推进", "宝箱开启", "锄大地"]
    assert win.btn_start.text() == "开始（dry-run）"
    assert win.btn_authorize.text() == "授权执行"
    assert win.btn_stop.text() == "急停"
    # 右侧必须有状态与最近一次识别截图两块
    assert win.lb_scene.text() == "—"
    assert win.shot.text() == "尚无识别截图"
    assert "dry-run" in win.lb_mode.text()
    assert "未授权" in win.lb_auth.text()


def test_bottom_bar_has_exactly_three_buttons(window, qapp) -> None:
    """底栏必须恰好是三按钮：开始（dry-run）/ 授权执行 / 急停。"""
    win, _tmp = window
    from PySide6.QtWidgets import QPushButton

    buttons = []
    for index in range(win.bottom_bar.count()):
        item = win.bottom_bar.itemAt(index)
        widget = item.widget() if item is not None else None
        if isinstance(widget, QPushButton):
            buttons.append(widget)
    assert [b.text() for b in buttons] == ["开始（dry-run）", "授权执行", "急停"]


def test_emergency_stop_without_worker_reports_immediately(window, qapp) -> None:
    """没有观察线程时，急停也必须如实回报生效耗时，不能停在"等待确认"。"""
    win, tmp = window
    QTest.mouseClick(win.btn_stop, Qt.LeftButton)
    qapp.processEvents()
    assert "急停生效" in win.lb_stop.text()
    assert win.lb_state.text() == "已急停"
    assert "emergency_stopped" in _audit_events(tmp / "first_screen_audit.jsonl")


def test_dry_run_updates_status_and_screenshot(window, qapp) -> None:
    win, tmp = window
    # 实时观察是左栏的独立入口（底栏「开始」跑的是任务链）
    win.on_observe()
    assert _wait_until(qapp, lambda: win.lb_scene.text() != "—"), "dry-run 未产出识别结果"
    assert win.lb_scene.text() == "daily_training"
    assert win.lb_conf.text() == "0.930"
    assert "ms" in win.lb_elapsed.text()
    assert not win.shot.pixmap().isNull(), "最近一次识别截图应显示抓到的帧"
    assert "非真实游戏画面" in win.lb_source.text()
    events = _audit_events(tmp / "first_screen_audit.jsonl")
    assert "dry_run_started" in events
    assert "dry_run_frame" in events


def test_failure_is_reported_as_failure_not_success(window, qapp) -> None:
    win, tmp = window
    win._source = FakeSource(error=fs.ObservationError("未找到游戏窗口：游戏未启动"))
    win.on_observe()
    assert _wait_until(qapp, lambda: win.lb_state.text().startswith("失败"))
    assert "未找到游戏窗口" in win.lb_state.text()
    assert win.shot.text() == "无画面（失败）"
    assert win.lb_scene.text() == "—"
    assert "dry_run_failed" in _audit_events(tmp / "first_screen_audit.jsonl")


def test_authorize_button_responds_but_creates_no_grant(window, qapp) -> None:
    win, tmp = window
    QTest.mouseClick(win.btn_authorize, Qt.LeftButton)
    qapp.processEvents()
    assert get_gate().current_grant is None, "未授权时不得创建授权"
    assert get_gate().state()["authorized"] is False
    assert "authorization_requested" in _audit_events(tmp / "first_screen_audit.jsonl")
    assert "未授权" in win.lb_auth.text()


def test_emergency_stop_stops_within_one_second(window, qapp) -> None:
    win, tmp = window
    win.on_observe()
    assert _wait_until(qapp, lambda: win.lb_scene.text() != "—")
    QTest.mouseClick(win.btn_stop, Qt.LeftButton)
    assert _wait_until(qapp, lambda: "急停生效" in win.lb_stop.text())
    text = win.lb_stop.text()
    latency = float(text.split("耗时")[1].replace("ms", "").strip())
    assert latency < 1000.0, f"急停耗时 {latency} ms，未在 1 秒内停住"
    assert get_gate().stopped is True
    events = _audit_events(tmp / "first_screen_audit.jsonl")
    assert "emergency_stop_requested" in events
    assert "emergency_stopped" in events


def test_dry_run_never_sends_real_input(window, qapp) -> None:
    win, tmp = window
    win.on_observe()
    assert _wait_until(qapp, lambda: win.lb_scene.text() != "—")
    gate = get_gate()
    assert gate.current_grant is None
    audit = tmp / "auth_audit.jsonl"
    events = []
    if audit.is_file():
        events = [json.loads(line)["event"] for line in audit.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert "input_attempt" not in events
    assert "input_result" not in events


def test_task_selection_switches_target_screens(window, qapp) -> None:
    win, _tmp = window
    win._select_task("chest")
    assert win.lb_task.text() == "宝箱开启"
    assert "chest_reward" in win.lb_target.text()
    win._select_task("daily")
    assert win.lb_task.text() == "每日任务"
    assert "daily_training" in win.lb_target.text()
