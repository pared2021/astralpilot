"""融合层置信度必须落在 [0,1]。

实测过的翻车：非游戏画面（采集时抓错窗口）被判 unknown 时，置信度返回 **1.0422**
——因为 best.total 是三路证据的**加权之和**（template 1.0 + ocr 0.85 + nn 1.15），
早退分支直接把它当置信度返回。
后果：界面显示"可信度 1.042"；采集脚本的 --min-confidence 闸门（阈值在 [0,1]）
对 >1 的值恒真，形同虚设。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from astralpilot.cognition.screens import ScreenGraph
from astralpilot.cognition.state import FusionConfig, StateEstimator
from astralpilot.core.types import Frame, NnPrediction, Perception

ROOT = Path(__file__).resolve().parents[1]


def _estimator() -> StateEstimator:
    graph = ScreenGraph.from_yaml(sorted((ROOT / "assets/screens").glob("*.yaml")))
    return StateEstimator(graph, FusionConfig())


def test_unknown_with_strong_nn_confidence_is_capped() -> None:
    estimator = _estimator()
    frame = Frame(np.zeros((8, 8, 3), np.uint8))
    perception = Perception(frame, nn=NnPrediction(labels={"unknown": 0.95}, known=True))
    estimate = estimator.estimate(perception)
    assert 0.0 <= estimate.confidence <= 1.0, f"置信度越界：{estimate.confidence}"


def test_confidence_always_within_unit_interval() -> None:
    """多种证据组合下，置信度都必须是 [0,1] 内的数。"""
    estimator = _estimator()
    frame = Frame(np.zeros((8, 8, 3), np.uint8))
    cases = [
        Perception(frame),
        Perception(frame, nn=NnPrediction(labels={"unknown": 0.99}, known=True)),
        Perception(frame, nn=NnPrediction(labels={"world": 0.99, "main_menu": 0.98}, known=True)),
        Perception(frame, nn=NnPrediction(labels={"world": 0.2}, known=False)),
    ]
    for perception in cases:
        estimate = estimator.estimate(perception)
        assert 0.0 <= estimate.confidence <= 1.0, f"置信度越界：{estimate.confidence}"
        for value in (estimate.labels or {}).values():
            assert 0.0 <= value <= 1.0, f"labels 里的置信度越界：{value}"
