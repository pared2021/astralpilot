"""第一屏「开始（dry-run）」= 任务链 dry-run + 后置条件判定。

要点：
1. 开始按钮跑的是**任务链**（合成环境），不是实时观察；
2. 判定结果逐条展示（✓/✗ + 数值），未达成项点名；
3. 审计必须标注 environment=synthetic、real_input=false（不得冒充真实任务结果）；
4. 底栏仍然恰好三个按钮（任务入口在左栏）。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pytest  # noqa: E402

pytest.importorskip("PySide6", reason="GUI extra is not installed")

from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from astralpilot.gui import first_screen as fs  # noqa: E402
from astralpilot.gui.app import _register_cjk_fonts  # noqa: E402


class _Source:
    def grab(self):
        raise fs.ObservationError("本测试不启动实时观察")

    def close(self) -> None:
        return None


class _Recognizer:
    def recognize(self, image, seq=0):
        return {"screen_id": "unknown", "confidence": 0.0, "known": False, "sources": {},
                "candidates": [], "reason": "", "templates": [], "ocr_texts": [],
                "nn": {}, "perception_ms": {}, "elapsed_ms": 0.0,
                "rejection_reason": "", "decision_text": ""}

    def graph(self):
        from types import SimpleNamespace

        return SimpleNamespace(nodes={})


def _runner(result: dict):
    def _run(task_id: str) -> dict:
        payload = dict(result)
        payload.setdefault("task_id", task_id)
        payload.setdefault("environment", "synthetic")
        payload.setdefault("real_input", False)
        return payload

    return _run


PASS_RESULT = {
    "verdict": "通过",
    "verdict_ok": True,
    "status": "success",
    "steps_done": 49,
    "steps_total": 49,
    "elapsed_ms": 38526.5,
    "message": "全部子目标达成",
    "conditions": [
        {"key": "signed_in", "name": "签到完成", "value": True, "passed": True},
        {"key": "daily_reward_claimed", "name": "每日实训奖励已领取", "value": True, "passed": True},
    ],
    "unmet": [],
    "metrics": {"steps": 49},
}

FAIL_RESULT = {
    "verdict": "未通过",
    "verdict_ok": False,
    "status": "failed",
    "steps_done": 12,
    "steps_total": 40,
    "elapsed_ms": 9000.0,
    "message": "达到任务步数上限",
    "conditions": [
        {"key": "chests_opened", "name": "开启数与清单一致", "value": 2, "passed": False},
    ],
    "unmet": ["未开启 3 个（清单 5，本次开启 2）"],
    "metrics": {"chests_opened": 2, "chests_total": 5},
}


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _register_cjk_fonts()
    app.setFont(QFont("Microsoft YaHei", 10))
    yield app
    app.quit()
    app.processEvents()


@pytest.fixture
def window(qapp, tmp_path):
    win = fs.FirstScreenWindow(source=_Source(), recognizer=_Recognizer(),
                               audit_path=tmp_path / "audit.jsonl",
                               task_runner=_runner(PASS_RESULT))
    win.resize(1180, 720)
    win.show()
    qapp.processEvents()
    yield win, tmp_path
    win.close()
    qapp.processEvents()


def _audit(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _pump(qapp, predicate, timeout=8.0) -> bool:
    import time

    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return bool(predicate())


def test_start_runs_task_chain_and_shows_verdict(window, qapp) -> None:
    win, tmp = window
    win.on_start()
    assert _pump(qapp, lambda: "通过" in win.lb_verdict.text()), win.lb_verdict.text()
    assert "[OK]" in win.lb_conditions.text()
    assert "签到完成" in win.lb_conditions.text()
    events = [e for e in _audit(tmp / "audit.jsonl") if e["event"] == "dry_run_task"]
    assert events, "审计里应有 dry_run_task 事件"
    record = events[0]
    assert record["environment"] == "synthetic"
    assert record["real_input"] is False
    assert record["verdict"] == "通过"


def test_failed_task_lists_unmet_items(window, qapp) -> None:
    win, tmp = window
    win._task_runner = _runner(FAIL_RESULT)
    win.on_start()
    assert _pump(qapp, lambda: "未通过" in win.lb_verdict.text())
    assert "未开启 3 个" in win.lb_conditions.text()
    assert "[NG]" in win.lb_conditions.text()


def test_bottom_bar_still_has_exactly_three_buttons(window, qapp) -> None:
    from PySide6.QtWidgets import QPushButton

    win, _tmp = window
    buttons = []
    for index in range(win.bottom_bar.count()):
        item = win.bottom_bar.itemAt(index)
        widget = item.widget() if item is not None else None
        if isinstance(widget, QPushButton):
            buttons.append(widget.text())
    assert buttons == ["开始（dry-run）", "授权执行", "急停"]


def test_task_dryrun_never_sends_input(window, qapp) -> None:
    win, _tmp = window
    win.on_start()
    _pump(qapp, lambda: "通过" in win.lb_verdict.text())
    from astralpilot.action.authorization import get_gate

    assert get_gate().current_grant is None
    assert get_gate().state()["authorized"] is False
