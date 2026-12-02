"""完整 OCR 语义组融合测试。"""

from __future__ import annotations

import numpy as np

from astralpilot.cognition.screens import ScreenGraph, ScreenNode
from astralpilot.cognition.state import FusionConfig, StateEstimator
from astralpilot.core.types import Frame, NnPrediction, OcrHit, Perception, Rect, TemplateHit


def graph() -> ScreenGraph:
    return ScreenGraph([
        ScreenNode(
            screen_id="phone_menu",
            ocr_semantic_groups=[["指南", "导航", "任务"]],
        ),
        ScreenNode(screen_id="main_menu"),
        ScreenNode(screen_id="unknown"),
    ])


def perception(texts: list[tuple[str, float]], nn: NnPrediction | None = None) -> Perception:
    frame = Frame(image=np.zeros((1080, 1920, 3), np.uint8), seq=1)
    hits = [OcrHit(text=text, rect=Rect(0, 0, 10, 10), score=score) for text, score in texts]
    return Perception(frame=frame, texts=hits, nn=nn)


def test_semantic_groups_survive_yaml_roundtrip(tmp_path):
    original = ScreenGraph([
        ScreenNode(screen_id="phone_menu", ocr_semantic_groups=[["指南", "导航", "任务"]]),
    ])
    path = original.save_yaml(tmp_path / "screens.yaml")
    loaded = ScreenGraph.from_yaml([path])
    assert loaded.get("phone_menu").ocr_semantic_groups == [["指南", "导航", "任务"]]


def test_complete_high_score_group_overrides_nn_rejection():
    est = StateEstimator(graph())
    perc = perception(
        [("指南", 0.99), ("导航", 0.99), ("任务", 0.99)],
        NnPrediction(labels={"unknown": 0.68, "main_menu": 0.30}, known=False),
    )
    out = est.estimate(perc)
    assert out.screen_id == "phone_menu"
    assert out.known is True
    assert out.sources["ocr"] == 1.0
    assert est.explain("phone_menu")["ocr_semantic"] is True
    assert "ocr_semantic" in out.reason


def test_partial_group_does_not_override_nn_rejection():
    est = StateEstimator(graph())
    perc = perception(
        [("指南", 0.99), ("导航", 0.99)],
        NnPrediction(labels={"unknown": 0.68, "main_menu": 0.30}, known=False),
    )
    out = est.estimate(perc)
    assert out.screen_id != "phone_menu"
    assert out.known is False


def test_low_score_group_does_not_override_nn_rejection():
    est = StateEstimator(graph())
    perc = perception(
        [("指南", 0.99), ("导航", 0.89), ("任务", 0.99)],
        NnPrediction(labels={"unknown": 0.68, "main_menu": 0.30}, known=False),
    )
    out = est.estimate(perc)
    assert out.screen_id != "phone_menu"
    assert out.known is False


def test_substring_is_not_a_complete_ocr_match():
    est = StateEstimator(graph())
    perc = perception(
        [("指南", 0.99), ("导航", 0.99), ("任务日志", 0.99)],
        NnPrediction(labels={"unknown": 0.68, "main_menu": 0.30}, known=False),
    )
    out = est.estimate(perc)
    assert out.screen_id != "phone_menu"
    assert out.known is False


def test_backpack_text_does_not_match_phone_menu_group():
    est = StateEstimator(graph())
    perc = perception(
        [("背包", 0.99), ("光锥", 0.99), ("强化", 0.99), ("任务日志", 0.99)],
        NnPrediction(labels={"main_menu": 0.43}, known=False),
    )
    out = est.estimate(perc)
    assert out.screen_id != "phone_menu"
    assert out.known is False


def test_overlay_keywords_do_not_match_daily_task_substrings():
    graph = ScreenGraph([
        ScreenNode(screen_id="daily_training", anchors={"daily/title": 1.0}),
        ScreenNode(screen_id="interact_prompt", keywords=["开启宝箱", "采集"], overlay=True),
    ])
    est = StateEstimator(graph)
    perc = perception(
        [("开启1个宝箱", 0.99), ("采集1份材料", 0.99)],
        NnPrediction(labels={"interact_prompt": 0.99, "daily_training": 0.98}, known=True),
    )
    perc.templates = [TemplateHit(template_id="daily/title", rect=Rect(0, 0, 10, 10), score=0.99)]
    out = est.estimate(perc)
    assert out.screen_id == "daily_training"
    assert out.primary == "daily_training"
    assert "interact_prompt" not in out.labels


def test_overlay_exact_keyword_still_creates_overlay():
    graph = ScreenGraph([
        ScreenNode(screen_id="world", anchors={"world/title": 1.0}),
        ScreenNode(screen_id="interact_prompt", keywords=["开启宝箱", "采集"], overlay=True),
    ])
    est = StateEstimator(graph)
    perc = perception(
        [("开启宝箱", 0.99)],
        NnPrediction(labels={"world": 0.98}, known=True),
    )
    perc.templates = [TemplateHit(template_id="world/title", rect=Rect(0, 0, 10, 10), score=0.99)]
    out = est.estimate(perc)
    assert out.screen_id == "world"
    assert out.primary == "interact_prompt"
    assert "interact_prompt" in out.labels


def test_semantic_threshold_is_configurable():
    est = StateEstimator(graph(), FusionConfig(ocr_semantic_min_score=0.95))
    perc = perception(
        [("指南", 0.94), ("导航", 0.99), ("任务", 0.99)],
        NnPrediction(labels={"unknown": 0.68, "main_menu": 0.30}, known=False),
    )
    out = est.estimate(perc)
    assert out.screen_id != "phone_menu"
    assert out.known is False
