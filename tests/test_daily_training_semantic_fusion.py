"""daily_training 完整 OCR 语义组融合测试。"""

from __future__ import annotations

import numpy as np
import pytest
import yaml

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
            labels={"unknown": 0.74, "phone_menu": 0.16},
            known=False,
        ),
    )


@pytest.mark.parametrize(
    "texts",
    [
        [("每日实训", 0.99), ("活跃度", 0.99)],
        [("每日实训", 0.99), ("领取奖励", 0.99)],
        [("每日实训", 0.99), ("前往", 0.99)],
    ],
)
def test_daily_complete_group_overrides_nn_rejection(texts):
    est = StateEstimator(graph())
    out = est.estimate(perception(texts))

    assert out.screen_id == "daily_training"
    assert out.known is True
    assert out.sources["ocr_semantic"] is True
    assert out.sources["ocr"] == 1.0
    assert "ocr_semantic" in out.reason


@pytest.mark.parametrize("term", ["活跃度", "领取奖励", "前往"])
def test_daily_real_title_and_dispatch_task_are_not_vetoed(term):
    est = StateEstimator(graph())
    out = est.estimate(perception([
        ("星际和平指南", 0.99), ("每日实训", 0.99), (term, 0.99),
        ("派遣委托或收取1次", 0.99), ("前往", 0.99),
    ]))

    assert out.screen_id == "daily_training"
    assert out.known is True
    assert out.sources["ocr_semantic"] is True


def test_daily_partial_group_does_not_override_nn_rejection():
    est = StateEstimator(graph())
    out = est.estimate(perception([("每日实训", 0.99)]))

    assert out.screen_id != "daily_training"
    assert out.known is False


def test_daily_low_score_group_does_not_override_nn_rejection():
    est = StateEstimator(graph())
    out = est.estimate(perception([("每日实训", 0.99), ("活跃度", 0.89)]))

    assert out.screen_id != "daily_training"
    assert out.known is False


def test_daily_substring_is_not_complete_match():
    est = StateEstimator(graph())
    out = est.estimate(perception([("每日实训任务", 0.99), ("活跃度", 0.99)]))

    assert out.screen_id != "daily_training"
    assert out.known is False


def test_phone_menu_daily_icon_does_not_create_daily_semantics():
    est = StateEstimator(graph())
    out = est.estimate(perception([
        ("指南", 0.99), ("导航", 0.99), ("任务", 0.99),
        ("每日实训", 0.99), ("邮件", 0.99), ("派遣", 0.99),
    ]))

    assert out.screen_id == "phone_menu"
    assert out.known is True
    assert out.sources["ocr_semantic"] is True
    assert "daily_training" not in out.labels


def test_interaction_task_text_does_not_create_daily_semantics():
    est = StateEstimator(graph())
    out = est.estimate(perception([
        ("开启1个宝箱", 0.99), ("采集1份材料", 0.99), ("前往", 0.99),
    ]))

    assert out.screen_id != "daily_training"
    assert out.known is False


@pytest.mark.parametrize(
    "order",
    [("guide_page", "daily_training"), ("daily_training", "guide_page")],
)
def test_daily_training_tie_priority_is_order_independent(tmp_path, order):
    nodes = {
        "guide_page": {
            "keywords": ["星际和平指南", "每日实训", "活跃度", "领取奖励"],
            "ocr_semantic_groups": [
                ["星际和平指南", "每日实训"],
                ["星际和平指南", "活跃度"],
                ["星际和平指南", "领取奖励"],
            ],
        },
        "daily_training": {
            "tie_priority": 10,
            "keywords": ["每日实训", "活跃度", "领取奖励", "前往"],
            "ocr_semantic_groups": [
                ["每日实训", "活跃度"],
                ["每日实训", "领取奖励"],
                ["每日实训", "前往"],
            ],
        },
    }
    path = tmp_path / "screens.yaml"
    path.write_text(
        yaml.safe_dump(
            {"screens": {name: nodes[name] for name in order}},
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    loaded = ScreenGraph.from_yaml([path])
    out = StateEstimator(loaded).estimate(perception([
        ("星际和平指南", 0.99), ("每日实训", 0.99), ("活跃度", 0.99),
    ]))

    assert out.screen_id == "daily_training"
    assert out.candidates[0][0] == "daily_training"
    assert out.candidates[1][0] == "guide_page"


def test_daily_groups_survive_yaml_roundtrip(tmp_path):
    original = graph()
    path = original.save_yaml(tmp_path / "screens.yaml")
    loaded = ScreenGraph.from_yaml([path])

    assert loaded.get("daily_training").ocr_semantic_groups == [
        ["每日实训", "活跃度"],
        ["每日实训", "领取奖励"],
        ["每日实训", "前往"],
    ]
    assert loaded.get("daily_training").tie_priority == 10
