"""零外部证据必须拒识（round34）。

锁死一个实测硬线破口：差分宇宙/乐园漫记模式选择页没有命中任何模板、
也没有命中任何 OCR 语义组，唯一支撑是 NN 的 p=0.852，却被接受成 world
（known=true，置信 0.826）。硬线要求"未知场景必须判 unknown、拒识 >= 99%"。

闸门位置：FusionConfig.reject_nn_only（默认 True）。

**关键**：守卫必须能在**真实界面图**上复现失效 ——
round34 第一版守卫用了自造 3 节点图（无 required_anchors），
于是永远不产生"必需锚点缺失"这类结构性否决，
而真实 screens.yaml 里有 8 个界面带 required_anchors、几乎每帧都产生它，
导致"否决优先"判据把闸门整个关掉（独立复核实测发现）。
所以这里补一条用真实 assets/screens/screens.yaml 的回归。
"""
from __future__ import annotations

import numpy as np

from astralpilot.cognition.screens import ScreenGraph, ScreenNode
from astralpilot.cognition.state import FusionConfig, StateEstimator
from astralpilot.core.config import ASSETS_DIR
from astralpilot.core.types import Frame, NnPrediction, OcrHit, Perception, Rect, TemplateHit


def _graph() -> ScreenGraph:
    return ScreenGraph.from_yaml([ASSETS_DIR / "screens" / "screens.yaml"])


def _perc(templates=(), texts=(), nn=None) -> Perception:
    f = Frame(image=np.zeros((1080, 1920, 3), np.uint8), seq=1)
    hits = [OcrHit(text=t, rect=Rect(0, 0, 10, 10), score=s) for t, s in texts]
    return Perception(frame=f, templates=list(templates), texts=hits, nn=nn)


def _hit(tid: str, score: float) -> TemplateHit:
    return TemplateHit(template_id=tid, rect=Rect(0, 0, 10, 10), score=score)


def test_nn_only_frame_is_rejected_as_unknown():
    """零外部证据 + NN 自信 -> 必须拒识（这是 round34 实测的破口）。"""
    est = StateEstimator(_graph())
    perc = _perc(nn=NnPrediction(labels={"world": 0.852, "main_menu": 0.486}, known=True))
    out = est.estimate(perc)
    assert out.screen_id == "unknown", out.reason
    assert out.known is False, out.reason


def test_real_graph_still_rejects_zero_evidence_frame():
    """**真实界面图**回归：必需锚点缺失这类结构性否决不得把零证据闸门关掉。

    真实 screens.yaml 里有 8 个界面带 required_anchors，每帧都会产生
    "veto:必需锚点缺失"。第一版守卫用自造图，结构上测不到这一点。
    """
    est = StateEstimator(_graph())
    perc = _perc(nn=NnPrediction(labels={"world": 0.852, "main_menu": 0.486}, known=True))
    out = est.estimate(perc)
    assert out.screen_id == "unknown", out.reason
    assert out.known is False, out.reason
    assert "零外部证据" in out.reason, out.reason


def test_real_graph_keeps_exclusion_veto_reason():
    """真实界面图上：OCR 排斥组命中时，理由仍应是"被排斥证据否决"，
    不能被零证据闸门抢走（既有语义不得回归）。
    """
    graph = _graph()
    est = StateEstimator(graph)
    # 背包 + 光锥 是 main_menu 的 OCR 排斥组
    perc = _perc(texts=[("背包", 0.99), ("光锥", 0.99)])
    perc.nn = NnPrediction(labels={"main_menu": 0.99}, known=True)
    out = est.estimate(perc)
    assert out.screen_id == "unknown", out.reason
    assert out.known is False, out.reason
    assert "被排斥证据否决" in out.reason, out.reason


def test_real_graph_template_evidence_still_accepted():
    """真实界面图上：有模板命中时不得误拒识（防止闸门开太大）。"""
    est = StateEstimator(_graph())
    perc = _perc([_hit("real/world/btn_map_real", 0.9)],
                 nn=NnPrediction(labels={"world": 0.9}, known=True))
    out = est.estimate(perc)
    assert out.screen_id == "world", out.reason
    assert out.known is True, out.reason

