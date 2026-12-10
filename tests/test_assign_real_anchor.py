"""round31：委托页(assign)的真实锚点 + 位置受限 OCR 语义组守卫。

背景（round30 标签审计查出的真模型错）：
206 帧评测集里 4 帧画面其实是**委托(assign)**页，但弱标签把它们标成了 phone_menu，
模型判成 main_menu（命中 main_menu 的关键词「进行中」——委托页上有「进行中的委托」）。
这不是标签问题，是模型确实认不出委托页。

根因：assign 节点**只有 mock 锚点**，真实画面上模板证据恒为空；
而它的关键词写的是「派遣委托/派遣」，真实游戏里该页标题是**「委托」**（版本文案差异）。

解法（两条并行，互为保险）：
1. 真实标题锚点 real/assign/title_real：正样本 0.997~1.0，负样本最高 0.511，窗口 0.486；
2. 位置受限 OCR 语义组 ["委托"]：标题区 ROI 上 4/4 委托帧读到、0/202 其它帧读到。
"""

from __future__ import annotations

import numpy as np

from astralpilot.cognition.screens import ScreenGraph, ScreenNode
from astralpilot.cognition.state import StateEstimator
from astralpilot.core.types import Frame, NnPrediction, OcrHit, Perception, Rect, TemplateHit

ASSIGN_REGION = Rect(100, 40, 600, 110)


def _graph() -> ScreenGraph:
    return ScreenGraph([
        ScreenNode(
            screen_id="assign",
            anchors={"real/assign/title_real": 1.0},
            ocr_scoped_groups=[["委托"]],
            ocr_regions=[ASSIGN_REGION],
            needs_ocr=True,
        ),
        ScreenNode(screen_id="main_menu"),
        ScreenNode(screen_id="world"),
        ScreenNode(screen_id="unknown"),
    ])


def _perc(texts, nn=None) -> Perception:
    frame = Frame(image=np.zeros((1080, 1920, 3), np.uint8), seq=1)
    hits = [OcrHit(text=t, rect=r, score=s) for t, s, r in texts]
    return Perception(frame=frame, texts=hits, nn=nn)


def test_assign_scoped_group_survives_yaml_roundtrip(tmp_path):
    original = ScreenGraph([
        ScreenNode(
            screen_id="assign",
            ocr_scoped_groups=[["委托"]],
            ocr_regions=[ASSIGN_REGION],
        ),
    ])
    path = original.save_yaml(tmp_path / "screens.yaml")
    loaded = ScreenGraph.from_yaml([path])
    assert loaded.get("assign").ocr_scoped_groups == [["委托"]]
    assert loaded.get("assign").ocr_regions == [ASSIGN_REGION]


def test_assign_title_text_in_region_beats_main_menu_keyword():
    """标题区读到「委托」-> 判 assign，即使 NN 猜 main_menu。"""
    est = StateEstimator(_graph())
    perc = _perc(
        [("委托", 0.988, Rect(102, 51, 53, 31))],
        NnPrediction(labels={"main_menu": 0.85}, known=True),
    )
    out = est.estimate(perc)
    assert out.screen_id == "assign", out.reason
    assert out.known is True
    assert "ocr_scoped" in out.reason


def test_same_text_outside_region_does_not_light_up_assign():
    """同一个词出现在区域外 -> 不算委托页（防止与手机菜单里的同名入口串台）。"""
    est = StateEstimator(_graph())
    perc = _perc(
        [("委托", 0.99, Rect(1299, 524, 84, 27))],
        NnPrediction(labels={"main_menu": 0.85}, known=True),
    )
    out = est.estimate(perc)
    assert out.screen_id != "assign", out.reason


def test_delegation_text_is_not_assign_title():
    """「进行中的委托」不算标题（子串不算完整命中）。"""
    est = StateEstimator(_graph())
    perc = _perc(
        [("进行中的委托", 0.99, Rect(102, 51, 53, 31))],
        NnPrediction(labels={"main_menu": 0.85}, known=True),
    )
    out = est.estimate(perc)
    assert out.screen_id != "assign", out.reason


def test_assign_real_template_evidence_alone_is_enough():
    """模板证据（真实标题锚点）本身就够判 assign，不依赖 OCR。"""
    est = StateEstimator(_graph())
    perc = _perc([], NnPrediction(labels={"main_menu": 0.85}, known=True))
    perc.templates = [TemplateHit(template_id="real/assign/title_real",
                                 rect=Rect(100, 45, 70, 42), score=0.997)]
    out = est.estimate(perc)
    assert out.screen_id == "assign", out.reason


def test_assign_scoped_group_requires_every_keyword():
    g = ScreenGraph([
        ScreenNode(
            screen_id="assign",
            ocr_scoped_groups=[["委托", "专属材料"]],
            ocr_regions=[ASSIGN_REGION],
        ),
        ScreenNode(screen_id="main_menu"),
        ScreenNode(screen_id="unknown"),
    ])
    est = StateEstimator(g)
    perc = _perc(
        [("委托", 0.99, Rect(102, 51, 53, 31))],
        NnPrediction(labels={"main_menu": 0.85}, known=True),
    )
    out = est.estimate(perc)
    assert out.screen_id != "assign", out.reason
