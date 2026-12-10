"""G19：真实执行路径上的"歧义拒绝"必须通过事件总线可见（不再只进日志）。"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import astralpilot.tasks.common as common
from astralpilot.core.config import Config
from astralpilot.core.logger import Ev, EventBus
from astralpilot.memory.experience import ExperienceStore
from astralpilot.runtime.engine import Engine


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
        common.reset_ambiguity_stats()
        common.AMBIGUOUS_REFUSALS = 1
        common.LAST_REFUSAL_REASON = "前往 命中 2 个同名候选，但都不在期望位置"
        after = engine._publish_control_refusal(0, "daily_training", "daily")
        assert after == 1
        assert events, "没有发布拒绝事件"
        ev = events[-1]
        assert ev.name == Ev.CONTROL_REFUSED
        assert ev.data["refusals"] == 1
        assert "期望位置" in ev.data["last_reason"]
        assert ev.data["screen_id"] == "daily_training"
        assert ev.data["task_id"] == "daily"
    finally:
        common.reset_ambiguity_stats()
        experience.close()


def test_no_refusal_publishes_nothing() -> None:
    bus = EventBus()
    engine, experience = _engine(bus)
    events = []
    bus.subscribe(Ev.CONTROL_REFUSED, events.append)
    try:
        common.reset_ambiguity_stats()
        assert engine._publish_control_refusal(0, "world", "daily") == 0
        assert not events
    finally:
        common.reset_ambiguity_stats()
        experience.close()


def test_event_name_is_registered() -> None:
    assert Ev.CONTROL_REFUSED == "control_refused"
