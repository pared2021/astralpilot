"""main_menu 完整 OCR 语义组融合测试。"""

from __future__ import annotations

import numpy as np
import pytest

from astralpilot.cognition.screens import ScreenGraph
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
            labels={"unknown": 0.76, "world": 0.14},
            known=False,
        ),
    )


@pytest.mark.parametrize(
    "texts",
    [
        [("开始探索", 0.99), ("副本挑战", 0.99)],
        [("开始探索", 0.99), ("手机", 0.99), ("地图", 0.99)],
        [("星穹铁道", 0.99), ("开始探索", 0.99)],
        [("主线已全部完成", 0.99), ("开始探索", 0.99)],
    ],
)
def test_main_menu_complete_group_overrides_nn_rejection(texts):
    est = StateEstimator(graph())
    out = est.estimate(perception(texts))

    assert out.screen_id == "main_menu"
    assert out.known is True
    assert out.sources["ocr_semantic"] is True
    assert out.sources["ocr"] == 1.0
    assert "ocr_semantic" in out.reason


def test_main_menu_partial_group_does_not_override_nn_rejection():
    est = StateEstimator(graph())
    out = est.estimate(perception([("开始探索", 0.99)]))

    assert out.screen_id != "main_menu"
    assert out.known is False


def test_main_menu_low_score_group_does_not_override_nn_rejection():
    est = StateEstimator(graph())
    out = est.estimate(perception([("开始探索", 0.99), ("副本挑战", 0.89)]))

    assert out.screen_id != "main_menu"
    assert out.known is False


def test_main_menu_substring_is_not_complete_match():
    est = StateEstimator(graph())
    out = est.estimate(perception([("开始探索任务", 0.99), ("副本挑战", 0.99)]))

    assert out.screen_id != "main_menu"
    assert out.known is False


def test_world_phone_and_map_do_not_create_main_menu_semantics():
    est = StateEstimator(graph())
    out = est.estimate(perception([("手机", 0.99), ("地图", 0.99)]))

    assert out.screen_id != "main_menu"
    assert out.known is False


def test_login_title_and_start_do_not_create_main_menu_semantics():
    est = StateEstimator(graph())
    out = est.estimate(perception([("星穹铁道", 0.99), ("开始游戏", 0.99)]))

    assert out.screen_id == "login"
    assert out.known is True
    assert "main_menu" not in out.labels


@pytest.mark.parametrize(
    "overlay",
    [
        [("背包", 0.99), ("光锥", 0.99)],
        [("背包", 0.99), ("强化", 0.99), ("详情", 0.99)],
        [("背包", 0.99), ("分解", 0.99)],
    ],
)
def test_inventory_overlay_vetoes_main_menu_positive_group_and_nn(overlay):
    est = StateEstimator(graph())
    perc = perception([("开始探索", 0.99), ("副本挑战", 0.99), *overlay])
    perc.nn = NnPrediction(labels={"main_menu": 0.99}, known=True)

    out = est.estimate(perc)

    assert out.screen_id == "unknown"
    assert out.known is False
    assert est.explain("main_menu")["veto"] is True
    assert any("OCR排斥组" in item for item in est.explain("main_menu")["evidence"])


@pytest.mark.parametrize(
    "overlay",
    [
        [("背包", 0.99)],
        [("背包", 0.99), ("光锥", 0.89)],
        [("背包栏", 0.99), ("光锥", 0.99)],
    ],
)
def test_partial_low_score_or_substring_overlay_does_not_veto_main_menu(overlay):
    est = StateEstimator(graph())
    out = est.estimate(perception([("开始探索", 0.99), ("副本挑战", 0.99), *overlay]))

    assert out.screen_id == "main_menu"
    assert out.known is True
    assert est.explain("main_menu")["veto"] is False


def test_vetoed_nn_candidate_cannot_return_through_fallback():
    est = StateEstimator(graph())
    perc = perception([("背包", 0.99), ("光锥", 0.99)])
    perc.nn = NnPrediction(labels={"main_menu": 0.99}, known=True)

    out = est.estimate(perc)

    assert out.screen_id == "unknown"
    assert out.known is False
    assert "被排斥证据否决" in out.reason


def test_top_candidates_include_veto_evidence():
    est = StateEstimator(graph())
    perc = perception([("背包", 0.99), ("光锥", 0.99)])
    perc.nn = NnPrediction(labels={"main_menu": 0.99}, known=True)

    est.estimate(perc)
    candidates = {item["screen_id"]: item for item in est.top_candidates(8)}

    assert candidates["main_menu"]["veto"] is True
    assert candidates["main_menu"]["evidence"] == [
        "veto:OCR排斥组['背包', '光锥']"
    ]


def test_main_menu_groups_survive_yaml_roundtrip(tmp_path):
    original = graph()
    path = original.save_yaml(tmp_path / "screens.yaml")
    loaded = ScreenGraph.from_yaml([path])

    assert loaded.get("main_menu").ocr_semantic_groups == [
        ["开始探索", "副本挑战"],
        ["开始探索", "手机", "地图"],
        ["星穹铁道", "开始探索"],
        ["主线已全部完成", "开始探索"],
    ]
    assert loaded.get("main_menu").ocr_exclude_groups == [
        ["背包", "光锥"],
        ["背包", "强化", "详情"],
        ["背包", "分解"],
    ]
