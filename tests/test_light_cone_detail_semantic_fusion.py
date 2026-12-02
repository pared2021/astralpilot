"""真实光锥详情完整 OCR 语义组融合测试。"""

from __future__ import annotations

import numpy as np
import pytest

from astralpilot.cognition.screens import ScreenGraph
from astralpilot.cognition.state import StateEstimator
from astralpilot.core.config import ASSETS_DIR
from astralpilot.core.types import Frame, NnPrediction, OcrHit, Perception, Rect


def graph() -> ScreenGraph:
    paths = sorted((ASSETS_DIR / "screens").glob("*.yaml"))
    return ScreenGraph.from_yaml(paths)


def perception(texts: list[tuple[str, float]]) -> Perception:
    frame = Frame(image=np.zeros((1080, 1920, 3), np.uint8), seq=1)
    hits = [
        OcrHit(text=text, rect=Rect(0, 0, 10, 10), score=score)
        for text, score in texts
    ]
    return Perception(
        frame=frame,
        texts=hits,
        nn=NnPrediction(labels={"unknown": 0.72, "phone_menu": 0.18}, known=False),
    )


@pytest.mark.parametrize("texts", [
    [("光锥详情", 0.99), ("叠影", 0.99)],
    [("光锥详情", 0.99), ("消耗材料", 0.99)],
    [("详情", 0.99), ("叠影", 0.99), ("自动置入", 0.99)],
])
def test_complete_group_overrides_nn_rejection(texts):
    out = StateEstimator(graph()).estimate(perception(texts))

    assert out.screen_id == "light_cone_detail"
    assert out.known is True
    assert out.sources["ocr_semantic"] is True
    assert out.sources["ocr"] == 1.0
    assert "ocr_semantic" in out.reason


def test_partial_group_does_not_override_nn_rejection():
    out = StateEstimator(graph()).estimate(perception([("光锥详情", 0.99)]))

    assert out.screen_id != "light_cone_detail"
    assert out.known is False


def test_low_score_group_does_not_override_nn_rejection():
    out = StateEstimator(graph()).estimate(perception([
        ("光锥详情", 0.99), ("叠影", 0.89),
    ]))

    assert out.screen_id != "light_cone_detail"
    assert out.known is False


def test_substring_is_not_complete_match():
    out = StateEstimator(graph()).estimate(perception([
        ("光锥详情页", 0.99), ("叠影", 0.99),
    ]))

    assert out.screen_id != "light_cone_detail"
    assert out.known is False


def test_backpack_light_cone_list_is_vetoed():
    estimator = StateEstimator(graph())
    out = estimator.estimate(perception([
        ("背包", 0.99), ("光锥数量", 0.99), ("详情", 0.99), ("叠影", 0.99),
    ]))

    assert out.screen_id != "light_cone_detail"
    assert out.known is False
    assert estimator.explain("light_cone_detail")["veto"] is True


def test_groups_survive_yaml_roundtrip(tmp_path):
    original = graph()
    path = original.save_yaml(tmp_path / "screens.yaml")
    loaded = ScreenGraph.from_yaml([path])

    assert loaded.get("light_cone_detail").ocr_semantic_groups == [
        ["光锥详情", "叠影"],
        ["光锥详情", "消耗材料"],
        ["详情", "叠影", "自动置入"],
    ]
    assert loaded.get("light_cone_detail").anchors == {}
    assert loaded.get("light_cone_detail").edge("close").target == "phone_menu"
