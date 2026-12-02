"""游戏窗口匹配的负对照测试。"""

from astralpilot.capture.window import _matches_game_window


def test_browser_title_is_not_a_game_window() -> None:
    title = "Release v2.27.1 · Shasnow/StarRailAssistant 和另外 2 个页面 - 个人 - Microsoft Edge Beta"

    assert _matches_game_window(title, "Chrome_WidgetWin_1", ["崩坏：星穹铁道", "Honkai: Star Rail"], "UnityWndClass") is False


def test_unity_game_window_matches() -> None:
    assert _matches_game_window("崩坏：星穹铁道", "UnityWndClass", ["崩坏：星穹铁道", "Honkai: Star Rail"], "UnityWndClass") is True


def test_class_mismatch_requires_explicit_opt_out() -> None:
    assert _matches_game_window("崩坏：星穹铁道", "CloudGameWindow", ["崩坏：星穹铁道"], "UnityWndClass") is False
    assert _matches_game_window("崩坏：星穹铁道", "CloudGameWindow", ["崩坏：星穹铁道"], "") is True
