"""round30：位置受限的 OCR 语义组（ocr_scoped_groups）。

为什么要有这个机制（实测根因）：
- travel_stories 的标题锚点 real/travel_stories/title_real 裁的是 [40,20,320,90]，
  这块画面里有**轮播的活动横幅美术**，不同活动页的背景像素完全不同；
- 30 帧真实旅情事记帧里，20 帧模板命中 0.97，10 帧只有 0.15~0.73（阈值 0.9 不过），
  于是这 10 帧模板证据为空，NN 又猜 world -> 整屏判成 world（实测 10/30 误判）；
- 整屏 OCR 也救不回来：手机菜单页里也有「旅情事记」按钮（x=1299），
  只按文本匹配的话旅情事记页与手机菜单页会互相串台。

解法：OCR 语义组加上**位置约束** —— 文本必须出现在该界面登记的 ocr_regions 内。
实测：标题区 ROI OCR 在 30/30 旅情事记帧读到「旅情事记」，0/176 其它帧读到。
"""

from __future__ import annotations

import numpy as np

from astralpilot.cognition.screens import ScreenGraph, ScreenNode
from astralpilot.cognition.state import FusionConfig, StateEstimator
from astralpilot.core.types import Frame, NnPrediction, OcrHit, Perception, Rect, TemplateHit

TITLE_REGION = Rect(20, 20, 700, 120)


def _graph() -> ScreenGraph:
    return ScreenGraph([
        ScreenNode(
            screen_id="travel_stories",
            ocr_scoped_groups=[["旅情事记"]],
            ocr_regions=[TITLE_REGION],
            needs_ocr=True,
        ),
        ScreenNode(screen_id="phone_menu"),
        ScreenNode(screen_id="world"),
        ScreenNode(screen_id="unknown"),
    ])


def _perc(texts: list[tuple[str, float, Rect]], nn: NnPrediction | None = None) -> Perception:
    frame = Frame(image=np.zeros((1080, 1920, 3), np.uint8), seq=1)
    hits = [OcrHit(text=t, rect=r, score=s) for t, s, r in texts]
    return Perception(frame=frame, texts=hits, nn=nn)


def test_scoped_group_survives_yaml_roundtrip(tmp_path):
    original = ScreenGraph([
        ScreenNode(
            screen_id="travel_stories",
            ocr_scoped_groups=[["旅情事记"]],
            ocr_regions=[TITLE_REGION],
        ),
    ])
    path = original.save_yaml(tmp_path / "screens.yaml")
    loaded = ScreenGraph.from_yaml([path])
    assert loaded.get("travel_stories").ocr_scoped_groups == [["旅情事记"]]
    assert loaded.get("travel_stories").ocr_regions == [TITLE_REGION]


def test_title_text_inside_region_overrides_nn():
    """标题词出现在标题区 -> 判 travel_stories，即使 NN 猜 world。"""
    est = StateEstimator(_graph())
    perc = _perc(
        [("旅情事记", 0.998, Rect(101, 39, 84, 27))],
        NnPrediction(labels={"world": 0.91}, known=True),
    )
    out = est.estimate(perc)
    assert out.screen_id == "travel_stories", out.reason
    assert out.known is True
    assert "ocr_scoped" in out.reason


def test_same_text_outside_region_does_not_light_up_the_screen():
    """同一个词出现在**区域外**（手机菜单里的同名按钮）-> 不算旅情事记页。"""
    est = StateEstimator(_graph())
    perc = _perc(
        [("旅情事记", 0.999, Rect(1299, 524, 84, 27))],
        NnPrediction(labels={"world": 0.91}, known=True),
    )
    out = est.estimate(perc)
    assert out.screen_id != "travel_stories", out.reason


def test_substring_is_not_a_complete_scoped_match():
    """子串不算命中（「活动札记旅情事记」不是「旅情事记」）。"""
    est = StateEstimator(_graph())
    perc = _perc(
        [("活动札记旅情事记", 0.99, Rect(101, 39, 200, 27))],
        NnPrediction(labels={"world": 0.91}, known=True),
    )
    out = est.estimate(perc)
    assert out.screen_id != "travel_stories", out.reason


def test_low_score_scoped_match_does_not_count():
    est = StateEstimator(_graph())
    perc = _perc(
        [("旅情事记", 0.85, Rect(101, 39, 84, 27))],
        NnPrediction(labels={"world": 0.91}, known=True),
    )
    out = est.estimate(perc)
    assert out.screen_id != "travel_stories", out.reason


def test_scoped_group_requires_every_keyword():
    """组内两条文本必须都在区域内；缺一条就不成立。"""
    g = ScreenGraph([
        ScreenNode(
            screen_id="travel_stories",
            ocr_scoped_groups=[["旅情事记", "活动札记"]],
            ocr_regions=[TITLE_REGION],
        ),
        ScreenNode(screen_id="world"),
        ScreenNode(screen_id="unknown"),
    ])
    est = StateEstimator(g)
    perc = _perc(
        [("旅情事记", 0.99, Rect(101, 39, 84, 27))],
        NnPrediction(labels={"world": 0.91}, known=True),
    )
    out = est.estimate(perc)
    assert out.screen_id != "travel_stories", out.reason


def test_scoped_group_still_counts_with_template_evidence():
    """模板与位置受限 OCR 同时命中时，两路互证加成照常生效。"""
    est = StateEstimator(_graph())
    perc = _perc(
        [("旅情事记", 0.998, Rect(101, 39, 84, 27))],
        NnPrediction(labels={"travel_stories": 0.8}, known=True),
    )
    perc.templates = [TemplateHit(template_id="real/travel_stories/title_real",
                                 rect=Rect(40, 20, 320, 90), score=0.97)]
    out = est.estimate(perc)
    assert out.screen_id == "travel_stories", out.reason
    assert out.sources["ocr"] == 1.0