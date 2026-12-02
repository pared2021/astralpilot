"""人类在场守卫纯逻辑测试：不读取真实前台、不安装钩子、不产生输入。

人工构造的 ctypes 结构体由测试局部变量强引用持有，直到 _observe 返回；
不能返回临时结构体的裸地址（对象释放后地址会悬空）。
"""

from __future__ import annotations

import ctypes
from unittest.mock import Mock

import pytest

from astralpilot.action import guard
from astralpilot.action.guard import (
    KBDLLHOOKSTRUCT,
    LLKHF_INJECTED,
    LLMHF_INJECTED,
    LLMHF_LOWER_IL_INJECTED,
    MSLLHOOKSTRUCT,
    HumanPresenceGuard,
)


@pytest.fixture(autouse=True)
def winapi(monkeypatch):
    api = Mock()
    api.GetForegroundWindow.return_value = 123
    monkeypatch.setattr(guard, "user32", api)
    monkeypatch.setattr(guard, "kernel32", Mock())
    return api


def _mouse_struct(injected: bool) -> MSLLHOOKSTRUCT:
    st = MSLLHOOKSTRUCT()
    st.pt.x, st.pt.y = 100, 100
    st.flags = LLMHF_INJECTED if injected else 0
    return st


def _kb_struct(injected: bool) -> KBDLLHOOKSTRUCT:
    st = KBDLLHOOKSTRUCT()
    st.vkCode = 0x41
    st.flags = LLKHF_INJECTED if injected else 0
    return st


def test_injected_events_are_ignored():
    g = HumanPresenceGuard(grace_seconds=1.0)
    mouse, keyboard = _mouse_struct(True), _kb_struct(True)
    g._observe(True, ctypes.addressof(mouse))
    g._observe(False, ctypes.addressof(keyboard))
    assert g.stats.injected_ignored == 2
    assert g.stats.human_events == 0
    assert not g.human_active


def test_lower_integrity_mouse_injection_is_ignored():
    g = HumanPresenceGuard()
    mouse = _mouse_struct(False)
    mouse.flags = LLMHF_LOWER_IL_INJECTED
    g._observe(True, ctypes.addressof(mouse))
    assert g.stats.injected_ignored == 1
    assert g.stats.human_events == 0


def test_physical_events_trigger_human_active(monkeypatch):
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(guard.time, "time", clock)
    g = HumanPresenceGuard(grace_seconds=0.4)
    mouse = _mouse_struct(False)
    g._observe(True, ctypes.addressof(mouse))
    assert g.stats.human_events == 1
    assert g.human_active
    clock.return_value = 100.5
    assert not g.human_active, "静默期过后应恢复可行动"


def test_on_human_callback_fires_only_for_physical():
    calls = []
    g = HumanPresenceGuard(grace_seconds=1.0, on_human=lambda: calls.append(1))
    injected, physical = _kb_struct(True), _kb_struct(False)
    g._observe(False, ctypes.addressof(injected))
    assert calls == []
    g._observe(False, ctypes.addressof(physical))
    assert calls == [1]


def test_can_act_yields_when_human_active():
    g = HumanPresenceGuard(grace_seconds=5.0, require_foreground=False)
    ok, why = g.can_act()
    assert ok and why == ""
    g.note_human("test")
    ok, why = g.can_act()
    assert not ok
    assert "真人" in why
    assert g.stats.yields >= 1


def test_can_act_yields_when_game_not_foreground():
    g = HumanPresenceGuard(grace_seconds=1.0, require_foreground=True)
    g.bind_target(456)
    ok, why = g.can_act()
    assert not ok
    assert "前台" in why
    g.bind_target(123)
    assert g.can_act() == (True, "")
    assert g.target_hwnd == 123


@pytest.mark.parametrize("hwnd", [None, 0])
@pytest.mark.parametrize("require_foreground", [True, False])
def test_no_foreground_fails_closed(winapi, hwnd, require_foreground):
    winapi.GetForegroundWindow.return_value = hwnd
    g = HumanPresenceGuard(require_foreground=require_foreground)
    ok, why = g.can_act()
    assert not ok
    assert "无前台" in why


def test_foreground_query_error_fails_closed(winapi):
    winapi.GetForegroundWindow.side_effect = OSError("desktop unavailable")
    assert not HumanPresenceGuard(require_foreground=False).can_act()[0]


def test_guard_disabled_always_allows():
    g = HumanPresenceGuard(grace_seconds=5.0, require_foreground=True)
    g.enabled = False
    g.bind_target(456)
    g.note_human("test")
    ok, _ = g.can_act()
    assert ok


def test_report_shape():
    g = HumanPresenceGuard(grace_seconds=1.0, require_foreground=False)
    keyboard = _kb_struct(False)
    g._observe(False, ctypes.addressof(keyboard))
    r = g.report()
    assert set(r) == {
        "enabled", "grace_seconds", "require_foreground", "human_active", "game_in_foreground",
        "human_events", "injected_ignored", "yields", "seconds_since_human", "last_reason",
    }
    assert r["human_events"] == 1
    assert r["last_reason"] == ""  # 不记录按键文本、扫描码或键值。
