"""拒识规则回归：NN top-1 是自己学出来的 "unknown" 类时，一律判拒识。

背景（round04 冻结集实测）：OOD 分数在真实帧上分不开开集与支持集，
但 NN 的 top-1 标签在 11/12 帧真实标题屏上就是 "unknown"（置信 0.74~0.81）。
这个信号以前没接到拒识上，导致 NN 层开集拒识率 0%。

只读：不连游戏、不发送任何输入。
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from astralpilot.core.types import Frame

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def predictor():
    from astralpilot.perception.uinet.infer import UiNetPredictor

    try:
        instance = UiNetPredictor()
        instance.ensure_loaded()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"NN 模型不可用：{exc}")
    return instance


def _crafted_logits(predictor, top_label: str) -> np.ndarray:
    logits = np.full(len(predictor.labels), -4.0, dtype=np.float32)
    index = predictor.labels.index(top_label)
    logits[index] = 4.0
    return logits


def _frame() -> Frame:
    image = np.zeros((64, 64, 3), dtype=np.uint8)
    return Frame(image=image, seq=0, source="unit-test")


def test_unknown_top1_is_rejected(predictor) -> None:
    """top-1 = unknown 时 known 必须为 False。"""
    logits = _crafted_logits(predictor, "unknown")
    predictor._forward = lambda x: (logits[None, :], np.zeros((1, 128), np.float32), None)  # type: ignore[method-assign]
    prediction = predictor.predict(_frame().image, with_ood=False)
    assert prediction.labels
    assert max(prediction.labels, key=prediction.labels.get) == "unknown"
    assert prediction.known is False


def test_normal_top1_is_not_rejected(predictor) -> None:
    """top-1 是正常界面时不得被这条规则误拒。"""
    logits = _crafted_logits(predictor, "world")
    predictor._forward = lambda x: (logits[None, :], np.zeros((1, 128), np.float32), None)  # type: ignore[method-assign]
    prediction = predictor.predict(_frame().image, with_ood=False)
    assert max(prediction.labels, key=prediction.labels.get) == "world"
    assert prediction.known is True


def test_rule_can_be_disabled(predictor) -> None:
    """开关可关：关掉后行为回到旧逻辑。"""
    logits = _crafted_logits(predictor, "unknown")
    predictor._forward = lambda x: (logits[None, :], np.zeros((1, 128), np.float32), None)  # type: ignore[method-assign]
    predictor.cfg.reject_on_unknown_class = False
    try:
        prediction = predictor.predict(_frame().image, with_ood=False)
        assert prediction.known is True
    finally:
        predictor.cfg.reject_on_unknown_class = True


def test_real_title_screen_frames_are_rejected(predictor) -> None:
    """集成检查：冻结集里的真实标题屏帧必须被判拒识。"""
    manifest = ROOT / "data/reports/round04/manifest_clean.json"
    if not manifest.is_file():
        pytest.skip("缺少 round04 冻结集清单")
    frames = json.loads(manifest.read_text(encoding="utf-8"))["frames"]
    title = [f for f in frames if f["label"] == "login"][:12]
    if not title:
        pytest.skip("冻结集里没有标题屏帧")
    rejected = 0
    for spec in title:
        import cv2

        image = cv2.imread(spec["path"], cv2.IMREAD_COLOR)
        if image is None:
            continue
        prediction = predictor.predict(image, with_ood=True)
        rejected += int(not prediction.known)
    assert rejected >= 11, f"真实标题屏拒识数 {rejected}/12 低于预期 11"
