"""G16：同形控件（同一界面上多个同名按钮）必须按"期望位置"消歧，不能点错实例。

背景：每日实训页上有三个"前往"、多个"领取"；只按文字取第一个命中 → 可能点错实例，
      而"点错领取/删除"直接违反"不可逆操作误触发 = 0"的硬线。
"""
from __future__ import annotations

import numpy as np

from astralpilot.core.types import Frame, MatchMethod, OcrHit, Perception, Rect, TemplateHit
from astralpilot.tasks.base import TaskContext
from astralpilot.tasks.common import find_control


class _Asset:
    def __init__(self, label: str, text: str, kind: str, rect: Rect) -> None:
        self.label = label
        self.text = text
        self.kind = kind
        self.rect = rect


class _Store:
    """find_control 只用 template_ids() / get()，这里给最小替身。"""

    def __init__(self, assets: dict[str, _Asset]) -> None:
        self._assets = assets

    def template_ids(self) -> list[str]:
        return list(self._assets)

    def get(self, template_id: str) -> _Asset:
        return self._assets[template_id]


def _ctx(perc: Perception) -> TaskContext:
    return TaskContext(screen_id="daily_training", perception=perc)


def test_ocr_picks_the_instance_inside_the_expected_rect() -> None:
    store = _Store({"real/daily_training/btn_goto_real": _Asset("前往", "前往", "button", Rect(700, 800, 55, 33))})
    frame = Frame(np.zeros((1080, 1920, 3), np.uint8))
    perc = Perception(frame, texts=[
        OcrHit(text="前往", rect=Rect(400, 805, 50, 30), score=0.99),   # 同名但位置不对
        OcrHit(text="前往", rect=Rect(718, 808, 50, 30), score=0.98),   # 落在期望位置里
    ])
    pt = find_control(_ctx(perc), ["前往"], store=store)
    assert pt is not None
    assert pt[0] >= 700 and pt[0] <= 770, f"点到了错误的实例：{pt}"


def test_single_candidate_is_unchanged() -> None:
    store = _Store({"real/daily_training/btn_goto_real": _Asset("前往", "前往", "button", Rect(700, 800, 55, 33))})
    frame = Frame(np.zeros((1080, 1920, 3), np.uint8))
    perc = Perception(frame, texts=[OcrHit(text="前往", rect=Rect(418, 812, 53, 29), score=0.99)])
    pt = find_control(_ctx(perc), ["前往"], store=store)
    assert pt == (444, 826), pt


def test_template_path_prefers_the_hit_at_the_expected_position() -> None:
    store = _Store({"real/daily_training/btn_goto_real": _Asset("前往", "前往", "button", Rect(700, 800, 55, 33))})
    frame = Frame(np.zeros((1080, 1920, 3), np.uint8))
    perc = Perception(frame, templates=[
        # 分数更高的那个反而在别的位置（游戏里同形按钮）
        TemplateHit(template_id="real/daily_training/btn_goto_real", rect=Rect(400, 805, 55, 33),
                    score=0.99, method=MatchMethod.TEMPLATE),
        TemplateHit(template_id="real/daily_training/btn_goto_real", rect=Rect(710, 808, 55, 33),
                    score=0.97, method=MatchMethod.TEMPLATE),
    ])
    pt = find_control(_ctx(perc), ["前往"], store=store)
    assert pt is not None
    assert pt[0] >= 700 and pt[0] <= 770, f"点到了错误的实例：{pt}"


def test_region_constraint_still_wins() -> None:
    store = _Store({"real/daily_training/btn_goto_real": _Asset("前往", "前往", "button", Rect(700, 800, 55, 33))})
    frame = Frame(np.zeros((1080, 1920, 3), np.uint8))
    perc = Perception(frame, texts=[
        OcrHit(text="前往", rect=Rect(718, 808, 50, 30), score=0.98),
        OcrHit(text="前往", rect=Rect(418, 812, 50, 30), score=0.99),
    ])
    pt = find_control(_ctx(perc), ["前往"], region=Rect(380, 790, 120, 80), store=store)
    assert pt is not None
    assert pt[0] < 600, f"region 约束被绕过：{pt}"
