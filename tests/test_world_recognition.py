"""大世界识别回归测试：状态变体下也必须认对。

两次实测踩坑都出在"只用一帧静态 world 验证识别"：
1. `map/warp4` 在转过视角的 world 帧上以 0.817 误命中（小地图传送点像地图图标），
   把 world 判成 map → 机器人连点 109 次地图返回键，每步 -0.70。
2. `world/icon_minimap`、`world/bar_compass` 本身是动态区域，转向后就不再匹配，
   当锚点等于自废武功（bar_compass 已被审计撤销锚点资格）。

所以这里直接在合成环境里转视角+走位，生成 8 个真实变体帧逐一断言。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from astralpilot.cognition.screens import ScreenGraph
from astralpilot.cognition.state import StateEstimator
from astralpilot.core.types import Action, Frame, OcrHit, Perception, Rect
from astralpilot.runtime.bootstrap import build_stack

OVERRIDES = {
    "capture.backend": "synthetic", "action.backend": "mock",
    "capture.fps_limit": 0, "engine.tick_interval": 0.0,
    "perception.nn.enabled": False, "perception.ocr.enabled": True,
    "learning.enabled": False,
}


@pytest.fixture(scope="module")
def stack():
    from mockgame.env import MockHSREnv

    env = MockHSREnv(seed=0, scenario="chest")
    env.reset()
    env.force_screen("world")
    st = build_stack(env=env, overrides=OVERRIDES)
    return env, st["engine"]


def test_world_recognized_across_heading_and_position_variants(stack) -> None:
    env, engine = stack
    wrong: list[str] = []
    for trial in range(8):
        env.step(Action.turn(dx=-300, reason="转视角"))
        env.step(Action.hold_move(["w"], 0.35, reason="前进"))
        if env.screen_id != "world":       # 走进战斗/交互就拉回大世界，只考察 world 帧
            env.force_screen("world")
        frame = engine.producer.next()
        truth = (frame.meta or {}).get("truth") or {}
        perc = engine.perception.perceive(frame, hint=["world"])
        est = engine.estimator.estimate(perc, hint=["world"])
        labels = list((truth.get("labels") or {}).keys())
        if est.screen_id != truth.get("screen_id") and est.screen_id not in labels:
            wrong.append(f"#{trial} truth={truth.get('screen_id')} est={est.screen_id} "
                         f"conf={est.confidence:.2f}")
    assert not wrong, f"world 变体帧被误识: {wrong}"


def test_compass_strip_is_not_a_world_anchor(stack) -> None:
    """指南针条随朝向滚动，不能当 world 的识别锚点。"""
    _, engine = stack
    node = engine.graph.require("world")
    assert "mock/world/bar_compass" not in node.anchors
    assert node.anchors, "world 至少要有静态 HUD 锚点（btn_phone/btn_map/bar_hotkey）"


def test_real_currency_wars_poi_is_world_anchor(stack) -> None:
    _, engine = stack
    node = engine.graph.require("world")
    assert node.anchors["real/world/poi_currency_wars"] == 1.0


def test_real_currency_wars_prompt_is_interaction_overlay(stack) -> None:
    _, engine = stack
    node = engine.graph.require("interact_prompt")
    assert node.overlay is True
    assert node.anchors["real/interact_prompt/btn_currency_wars"] == 1.0


def _estimate_real_screen_texts(texts: list[str]):
    graph = ScreenGraph.from_yaml([
        Path(__file__).resolve().parents[1] / "assets/screens/screens.yaml",
    ])
    perception = Perception(
        Frame(np.zeros((1080, 1920, 3), np.uint8)),
        texts=[OcrHit(text, Rect(100, 100 + index * 30, 180, 25), score=0.99)
               for index, text in enumerate(texts)],
    )
    return StateEstimator(graph).estimate(perception)


def test_real_map_title_ocr_identifies_map_without_mock_template() -> None:
    estimate = _estimate_real_screen_texts(["星轨航图", "朝露公馆", "导航", "1层", "2层"])
    assert estimate.screen_id == "map", estimate.reason


def test_world_location_and_interaction_text_is_not_map() -> None:
    estimate = _estimate_real_screen_texts(["朝露公馆", "货币战争", "丹恒·饮月", "花火"])
    assert estimate.screen_id != "map", estimate.reason
