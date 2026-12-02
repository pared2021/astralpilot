"""action 包：按一下。"""

from __future__ import annotations

from astralpilot.action.base import Controller, RecordingController
from astralpilot.action.hotkey import HotkeyListener, HotkeyState
from astralpilot.core.config import Config


def build_controller(cfg: Config, env=None) -> Controller:  # noqa: ANN001
    """按配置构造输入控制器。backend: win32 | directinput | background | mock。"""
    backend = cfg.get("action.backend", "win32")
    humanize = bool(cfg.get("action.humanize", True))
    jitter = int(cfg.get("action.jitter_px", 2))
    if backend == "mock" or env is not None:
        from astralpilot.action.mock import MockController

        if env is None:
            raise ValueError("backend=mock 需要传入 env")
        return MockController(env)
    if backend == "background":
        from astralpilot.action.win32ctl import BackgroundController
        from astralpilot.capture.window import find_game_window

        w = find_game_window(cfg.get("game.window_title_keywords"), cfg.get("game.window_class", "UnityWndClass"))
        if w is None:
            raise RuntimeError("后台输入模式需要先找到游戏窗口")
        return BackgroundController(w.hwnd, humanize=humanize)
    from astralpilot.action.win32ctl import DirectInputController, Win32Controller

    common = dict(
        humanize=humanize,
        jitter_px=jitter,
        click_delay=cfg.get("action.click_delay", [0.04, 0.11]),
        key_delay=cfg.get("action.key_delay", [0.03, 0.08]),
        move_duration=cfg.get("action.move_duration", [0.08, 0.22]),
        turn_sensitivity=float(cfg.get("action.turn_sensitivity", 1.0)),
        require_foreground=bool(cfg.get("safety.require_foreground", True)),
    )
    return DirectInputController(**common) if backend == "directinput" else Win32Controller(**common)


__all__ = [
    "Controller",
    "RecordingController",
    "HotkeyListener",
    "HotkeyState",
    "build_controller",
]
