"""必需锚点的命名空间分组语义（mock 渲染组 / 真实渲染组，任一组整体命中即满足）。

旧口径是"所有必需锚点都要中"（AND）。同一界面在 mock 与真实渲染下用的不是同一个模板，
于是真实画面必然被"必需锚点缺失"一票否决（G8 实测：登录模板命中 1.000 仍判 unknown）。

本文件锁住三件事：
1. 单命名空间节点仍是 AND（行为不变）；
2. 多命名空间节点按组判定，任一组整体命中即可；
3. 一组都不命中仍然否决。
"""

from __future__ import annotations

import numpy as np

from astralpilot.cognition.screens import ScreenGraph, ScreenNode
from astralpilot.cognition.state import FusionConfig, StateEstimator
from astralpilot.core.types import Frame, Perception, Rect, TemplateHit


def _hit(template_id: str, score: float = 0.95) -> TemplateHit:
    return TemplateHit(template_id=template_id, rect=Rect(10, 10, 40, 40), score=score)


def _graph() -> ScreenGraph:
    alpha = ScreenNode(
        screen_id="alpha",
        anchors={"mock/alpha/a": 1.0, "real/alpha/a": 1.0},
        required_anchors=["mock/alpha/a", "real/alpha/a"],
    )
    beta = ScreenNode(
        screen_id="beta",
        anchors={"mock/beta/a": 1.0, "mock/beta/b": 1.0},
        required_anchors=["mock/beta/a", "mock/beta/b"],
    )
    return ScreenGraph(nodes=[alpha, beta])


def _estimate(hits: list[TemplateHit]):
    frame = Frame(np.zeros((8, 8, 3), np.uint8))
    perception = Perception(frame, templates=hits)
    return StateEstimator(_graph(), FusionConfig()).estimate(perception)


def test_real_namespace_group_can_satisfy_required_anchors() -> None:
    """真实渲染组命中即成立（这正是 G8 之前登录界面被误杀的原因）。"""
    estimate = _estimate([_hit("real/alpha/a")])
    assert estimate.screen_id == "alpha", estimate.reason


def test_mock_namespace_group_can_satisfy_required_anchors() -> None:
    estimate = _estimate([_hit("mock/alpha/a")])
    assert estimate.screen_id == "alpha", estimate.reason


def test_single_namespace_stays_and_semantics() -> None:
    """单命名空间节点仍是 AND：缺一个必需锚点就否决。"""
    partial = _estimate([_hit("mock/beta/a")])
    assert partial.screen_id == "unknown", partial.reason
    complete = _estimate([_hit("mock/beta/a"), _hit("mock/beta/b")])
    assert complete.screen_id == "beta", complete.reason


def test_no_group_satisfied_is_still_vetoed() -> None:
    estimate = _estimate([_hit("mock/beta/a")])
    assert estimate.screen_id == "unknown"