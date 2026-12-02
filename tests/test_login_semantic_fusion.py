"""login 完整 OCR 语义组融合测试。"""

from __future__ import annotations

import numpy as np
import pytest

from astralpilot.cognition.screens import ScreenGraph, ScreenNode
from astralpilot.cognition.state import StateEstimator
from astralpilot.core.config import ASSETS_DIR
from astralpilot.core.types import Frame, NnPrediction, OcrHit, Perception, Rect


def graph() -> ScreenGraph:
    return ScreenGraph.from_yaml([ASSETS_DIR / "screens" / "screens.yaml"])


def perception(texts: list[tuple[str, float]]) -> Perception:
    frame = Frame(image=np.zeros((1080, 1920, 3), np.uint8), seq=1)
    hits = [
        OcrHit(text=text, rect=Rect(0, 0, 10, 10), score=score)
        for text, score in texts
    ]
    return Perception(
        frame=frame,
        texts=hits,
        nn=NnPrediction(
            labels={"unknown": 0.78, "main_menu": 0.12},
            known=False,
        ),
    )


@pytest.mark.parametrize(
    "texts",
    [
        [("星穹铁道", 0.99), ("开始游戏", 0.99)],
        [("星穹铁道", 0.99), ("登录", 0.99)],
        [("开始游戏", 0.99), ("登录", 0.99)],
    ],
)
def test_login_complete_group_overrides_nn_rejection(texts):
    est = StateEstimator(graph())
    out = est.estimate(perception(texts))

    assert out.screen_id == "login"
    assert out.known is True
    assert out.sources["ocr_semantic"] is True
    assert out.sources["ocr"] == 1.0
    assert "ocr_semantic" in out.reason


def test_login_partial_group_does_not_override_nn_rejection():
    est = StateEstimator(graph())
    out = est.estimate(perception([("星穹铁道", 0.99)]))

    assert out.screen_id != "login"
    assert out.known is False


def test_login_low_score_group_does_not_override_nn_rejection():
    est = StateEstimator(graph())
    out = est.estimate(perception([("星穹铁道", 0.99), ("开始游戏", 0.89)]))

    assert out.screen_id != "login"
    assert out.known is False


def test_login_substring_is_not_complete_match():
    est = StateEstimator(graph())
    out = est.estimate(perception([("星穹铁道登录页", 0.99), ("开始游戏", 0.99)]))

    assert out.screen_id != "login"
    assert out.known is False


def test_main_menu_title_does_not_create_login_semantics():
    est = StateEstimator(graph())
    out = est.estimate(perception([("星穹铁道", 0.99), ("开始探索", 0.99)]))

    assert out.screen_id == "main_menu"
    assert out.known is True
    assert out.sources["ocr_semantic"] is True
    assert "login" not in out.labels


def test_required_anchor_still_vetoes_without_complete_semantics():
    guarded = ScreenGraph([
        ScreenNode(
            screen_id="guarded",
            anchors={"guard/title": 1.0},
            required_anchors=["guard/title"],
            keywords=["普通关键词"],
        ),
    ])
    est = StateEstimator(guarded)
    out = est.estimate(perception([("普通关键词", 0.99)]))

    assert out.screen_id != "guarded"
    assert est.explain("guarded")["veto"] is True


def test_login_groups_survive_yaml_roundtrip(tmp_path):
    original = graph()
    path = original.save_yaml(tmp_path / "screens.yaml")
    loaded = ScreenGraph.from_yaml([path])

    assert loaded.get("login").ocr_semantic_groups == [
        ["星穹铁道", "开始游戏"],
        ["星穹铁道", "登录"],
        ["开始游戏", "登录"],
    ]
