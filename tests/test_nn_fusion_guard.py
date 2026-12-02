"""神经网络融合护栏回归测试。

锁死三个实测把 --nn 从 4/4 打到 0/4、识别率打到 ~27% 的根因：
1. NN 猜错不得推翻强模板+OCR 证据；
2. NN 不得在无模板/OCR 佐证时"召唤"叠加层（interact_prompt/network_error）；
3. 转向在线校准必须在 scan 里被真正调用（曾 observe 无调用点导致航位推算漂移 ~100m）。
"""

from __future__ import annotations

import numpy as np

from astralpilot.cognition.navigator import Navigator, TurnCalibrator
from astralpilot.cognition.screens import ScreenGraph, ScreenNode
from astralpilot.cognition.state import StateEstimator
from astralpilot.core.types import Frame, NnPrediction, Perception, Rect, TemplateHit


def _graph() -> ScreenGraph:
    return ScreenGraph([
        ScreenNode(screen_id="world", anchors={"w/a": 1.0}),
        ScreenNode(screen_id="battle", anchors={"b/a": 1.0}),
        ScreenNode(screen_id="interact_prompt", anchors={"i/a": 1.0}, overlay=True, dismiss=False),
    ])


def _perc(templates=(), nn=None) -> Perception:
    f = Frame(image=np.zeros((1080, 1920, 3), np.uint8), seq=1)
    return Perception(frame=f, templates=list(templates), nn=nn)


def _hit(tid: str, score: float) -> TemplateHit:
    return TemplateHit(template_id=tid, rect=Rect(0, 0, 10, 10), score=score)


def test_nn_wrong_label_cannot_overturn_strong_template():
    est = StateEstimator(_graph())
    perc = _perc([_hit("w/a", 0.95)], NnPrediction(labels={"battle": 0.99}, known=True))
    out = est.estimate(perc)
    assert out.screen_id == "world", out.reason


def test_nn_cannot_summon_overlay_without_corroboration():
    est = StateEstimator(_graph())
    perc = _perc([_hit("w/a", 0.95)],
                 NnPrediction(labels={"interact_prompt": 0.95, "world": 0.3}, known=True))
    out = est.estimate(perc)
    assert out.screen_id == "world", out.reason
    assert "interact_prompt" not in out.labels, "NN 单独召唤了叠加层"


def test_overlay_with_template_corroboration_still_reported():
    est = StateEstimator(_graph())
    perc = _perc([_hit("w/a", 0.9), _hit("i/a", 0.9)],
                 NnPrediction(labels={"interact_prompt": 0.9}, known=True))
    out = est.estimate(perc)
    assert out.screen_id == "world"
    assert "interact_prompt" in out.labels, "真实叠加层（有模板佐证）应被报告"


def test_nn_still_assists_when_template_weak():
    g = ScreenGraph([
        ScreenNode(screen_id="world", anchors={"w/a": 0.5}),
        ScreenNode(screen_id="battle", anchors={"b/a": 1.0}),
    ])
    est = StateEstimator(g)
    perc = _perc([_hit("w/a", 0.5)], NnPrediction(labels={"world": 0.9}, known=True))
    out = est.estimate(perc)
    assert out.screen_id == "world", "模板弱时 NN 应能辅助判定"


def test_unknown_label_never_becomes_known_screen():
    graph = ScreenGraph([
        ScreenNode(screen_id="world", anchors={"w/a": 1.0}),
        ScreenNode(screen_id="unknown"),
    ])
    est = StateEstimator(graph)
    perc = _perc(nn=NnPrediction(labels={"unknown": 0.68, "world": 0.20}, known=False))
    out = est.estimate(perc)
    assert out.screen_id == "unknown"
    assert out.known is False


def test_low_confidence_candidate_is_not_known():
    est = StateEstimator(_graph())
    perc = _perc([_hit("w/a", 0.30)], nn=None)

    out = est.estimate(perc)

    assert out.screen_id == "unknown"
    assert out.known is False


def test_nn_ood_probability_cannot_bypass_weak_template():
    est = StateEstimator(_graph())
    perc = _perc(
        [_hit("w/a", 0.10)],
        NnPrediction(labels={"world": 0.55}, known=False),
    )

    out = est.estimate(perc)

    assert out.is_unknown
    assert out.known is False


def test_strong_template_still_overrides_nn_ood():
    est = StateEstimator(_graph())
    perc = _perc(
        [_hit("w/a", 0.95)],
        NnPrediction(labels={"battle": 0.95}, known=False),
    )

    out = est.estimate(perc)

    assert out.screen_id == "world"
    assert out.known is True


def test_turn_calibrator_converges_to_true_ratio():
    calib = TurnCalibrator(6.4)
    for _ in range(20):
        calib.observe(300.0, 300.0 * 0.16)  # 环境真实 0.16 度/像素 => 6.25 px/度
    assert abs(calib.px_per_deg - 6.25) < 0.1, calib.px_per_deg


def test_scan_wires_turn_calibration(monkeypatch):
    nav = Navigator()
    nav._last_cmd = ("turn", -300)
    nav._last_heading = 100.0
    monkeypatch.setattr(nav, "_estimate_heading", lambda *a, **k: 52.0)  # 100 - 300*0.16
    f = Frame(image=np.zeros((1080, 1920, 3), np.uint8), seq=1)
    nav.scan(f)
    assert nav.calib.calls == 1, "scan 未把观测航向差反馈给转向校准器"
    assert abs(nav.calib.px_per_deg - 6.25) < 0.5
    assert nav._last_heading == 52.0