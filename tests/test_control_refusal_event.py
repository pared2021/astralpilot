"""G19/G22：真实执行路径上的"歧义拒绝"必须通过事件总线可见（不再只进日志）。"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

from astralpilot.core.config import Config
from astralpilot.core.logger import Ev, EventBus
from astralpilot.memory.experience import ExperienceStore
from astralpilot.runtime.engine import Engine
from astralpilot.tasks.base import TaskContext


def _engine(bus: EventBus):
    capture = Mock()
    capture.hwnd = 123
    capture.is_open = True
    controller = Mock()
    perception = Mock()
    perception.report.return_value = {}
    estimator = SimpleNamespace(stats={"unknown": 0, "calls": 0})
    planner = Mock()
    planner.report.return_value = {}
    planner.policy.updates = 0
    experience = ExperienceStore(":memory:")
    engine = Engine(Config(), capture, controller, perception, estimator,
                    planner, Mock(), experience, bus=bus)
    return engine, experience


def test_control_refusal_event_is_published() -> None:
    bus = EventBus()
    engine, experience = _engine(bus)
    events = []
    bus.subscribe(Ev.CONTROL_REFUSED, events.append)
    try:
        ctx = TaskContext()
        ctx.ambiguity_refusals = 1
        ctx.ambiguity_last_reason = "前往 命中 2 个同名候选，但都不在期望位置"
        ctx.ambiguity_last_event = {
            "keywords": ["前往"],
            "candidate_count": 2,
            "candidate_rects": [[400, 805, 50, 30], [1200, 805, 50, 30]],
            "expected_rects": [[700, 800, 55, 33]],
            "matched_count": 0,
            "reason": ctx.ambiguity_last_reason,
        }
        after = engine._publish_control_refusal(0, "daily_training", "daily", ctx)
        assert after == 1
        assert events, "没有发布拒绝事件"
        ev = events[-1]
        assert ev.name == Ev.CONTROL_REFUSED
        assert ev.data["refusals"] == 1
        assert "期望位置" in ev.data["last_reason"]
        assert ev.data["screen_id"] == "daily_training"
        assert ev.data["task_id"] == "daily"
        # 结构化字段也要在事件里（审计要按字段比对）
        assert ev.data["keywords"] == ["前往"]
        assert ev.data["candidate_count"] == 2
        assert ev.data["expected_rects"] == [[700, 800, 55, 33]]
    finally:
        experience.close()


def test_no_refusal_publishes_nothing() -> None:
    bus = EventBus()
    engine, experience = _engine(bus)
    events = []
    bus.subscribe(Ev.CONTROL_REFUSED, events.append)
    try:
        ctx = TaskContext()
        assert engine._publish_control_refusal(0, "world", "daily", ctx) == 0
        assert not events
    finally:
        experience.close()


def test_event_name_is_registered() -> None:
    assert Ev.CONTROL_REFUSED == "control_refused"
