"""G17：同名控件歧义无法消歧时，**拒绝点击**（不可逆动作的最后一道闸）。"""
from __future__ import annotations

import numpy as np

import astralpilot.tasks.common as common
from astralpilot.core.types import Frame, OcrHit, Perception, Rect
from astralpilot.tasks.base import TaskContext
from astralpilot.tasks.common import find_control


class _Asset:
    def __init__(self, label: str, text: str, kind: str, rect: Rect) -> None:
        self.label = label
        self.text = text
        self.kind = kind
        self.rect = rect


class _Store:
    def __init__(self, assets: dict[str, _Asset]) -> None:
        self._assets = assets

    def template_ids(self) -> list[str]:
        return list(self._assets)

    def get(self, template_id: str) -> _Asset:
        return self._assets[template_id]


def _ctx(perc: Perception) -> TaskContext:
    return TaskContext(screen_id="daily_training", perception=perc)


def test_ambiguity_without_expected_position_is_refused() -> None:
    """知道控件该长在哪、但候选都不在那儿 → 拒绝点（而不是点第一个）。"""
    store = _Store({"real/daily_training/btn_goto_real": _Asset("前往", "前往", "button", Rect(700, 800, 55, 33))})
    frame = Frame(np.zeros((1080, 1920, 3), np.uint8))
    perc = Perception(frame, texts=[
        OcrHit(text="前往", rect=Rect(400, 805, 50, 30), score=0.99),
        OcrHit(text="前往", rect=Rect(1200, 805, 50, 30), score=0.98),
    ])
    before = common.AMBIGUOUS_REFUSALS
    assert find_control(_ctx(perc), ["前往"], store=store) is None
    assert common.AMBIGUOUS_REFUSALS == before + 1


def test_resolvable_ambiguity_still_clicks() -> None:
    store = _Store({"real/daily_training/btn_goto_real": _Asset("前往", "前往", "button", Rect(700, 800, 55, 33))})
    frame = Frame(np.zeros((1080, 1920, 3), np.uint8))
    perc = Perception(frame, texts=[
        OcrHit(text="前往", rect=Rect(400, 805, 50, 30), score=0.99),
        OcrHit(text="前往", rect=Rect(718, 808, 50, 30), score=0.98),
    ])
    pt = find_control(_ctx(perc), ["前往"], store=store)
    assert pt is not None and pt[0] >= 700 and pt[0] <= 770, pt


def test_no_expected_position_keeps_old_behavior() -> None:
    """没有登记期望位置时不能硬拦（真实素材还没登记 rect 的界面仍要能点）。"""
    store = _Store({})
    frame = Frame(np.zeros((1080, 1920, 3), np.uint8))
    perc = Perception(frame, texts=[
        OcrHit(text="前往", rect=Rect(400, 805, 50, 30), score=0.99),
        OcrHit(text="前往", rect=Rect(1200, 805, 50, 30), score=0.98),
    ])
    pt = find_control(_ctx(perc), ["前往"], store=store)
    assert pt is not None
