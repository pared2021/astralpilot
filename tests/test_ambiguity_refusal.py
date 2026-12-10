"""G22：同名控件歧义无法消歧时，**拒绝点击**（不可逆动作的最后一道闸）；计数是**每任务**的。"""
from __future__ import annotations

import numpy as np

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
    """知道控件该长在哪、但候选都不在那儿 -> 拒绝（并记在**本任务**上）。"""
    store = _Store({"real/daily_training/btn_goto_real": _Asset("前往", "前往", "button", Rect(700, 800, 55, 33))})
    frame = Frame(np.zeros((1080, 1920, 3), np.uint8))
    perc = Perception(frame, texts=[
        OcrHit(text="前往", rect=Rect(400, 805, 50, 30), score=0.99),
        OcrHit(text="前往", rect=Rect(1200, 805, 50, 30), score=0.98),
    ])
    ctx = _ctx(perc)
    assert find_control(ctx, ["前往"], store=store) is None
    assert ctx.ambiguity_refusals == 1
    assert "期望位置" in ctx.ambiguity_last_reason
    # 结构化明细：统计与审计要按字段比对，不能只有一句人话
    event = ctx.ambiguity_last_event
    assert event["keywords"] == ["前往"]
    assert event["candidate_count"] == 2
    assert len(event["candidate_rects"]) == 2
    assert event["expected_rects"] == [[700, 800, 55, 33]]
    assert event["matched_count"] == 0


def test_resolvable_ambiguity_still_clicks() -> None:
    store = _Store({"real/daily_training/btn_goto_real": _Asset("前往", "前往", "button", Rect(700, 800, 55, 33))})
    frame = Frame(np.zeros((1080, 1920, 3), np.uint8))
    perc = Perception(frame, texts=[
        OcrHit(text="前往", rect=Rect(400, 805, 50, 30), score=0.99),
        OcrHit(text="前往", rect=Rect(718, 808, 50, 30), score=0.98),
    ])
    ctx = _ctx(perc)
    pt = find_control(ctx, ["前往"], store=store)
    assert pt is not None and pt[0] >= 700 and pt[0] <= 770, pt
    assert ctx.ambiguity_refusals == 0


def test_no_expected_position_keeps_old_behavior() -> None:
    """没有登记期望位置时不能硬拦（真实素材还没登记 rect 的界面仍要能点）。"""
    store = _Store({})
    frame = Frame(np.zeros((1080, 1920, 3), np.uint8))
    perc = Perception(frame, texts=[
        OcrHit(text="前往", rect=Rect(400, 805, 50, 30), score=0.99),
        OcrHit(text="前往", rect=Rect(1200, 805, 50, 30), score=0.98),
    ])
    ctx = _ctx(perc)
    pt = find_control(ctx, ["前往"], store=store)
    assert pt is not None
    assert ctx.ambiguity_refusals == 0


def test_refusal_history_accumulates_and_aggregates() -> None:
    """每次拒绝都要进历史，并能按关键词聚合（"哪类控件最容易被拒"）。"""
    from astralpilot.tasks.common import summarize_ambiguity_events

    store = _Store({"real/daily_training/btn_goto_real": _Asset("前往", "前往", "button", Rect(700, 800, 55, 33))})
    frame = Frame(np.zeros((1080, 1920, 3), np.uint8))
    perc = Perception(frame, texts=[
        OcrHit(text="前往", rect=Rect(400, 805, 50, 30), score=0.99),
        OcrHit(text="前往", rect=Rect(1200, 805, 50, 30), score=0.98),
    ])
    ctx = _ctx(perc)
    find_control(ctx, ["前往"], store=store)
    find_control(ctx, ["前往"], store=store)
    assert len(ctx.ambiguity_events) == 2
    summary = summarize_ambiguity_events(ctx.ambiguity_events)
    assert summary["total"] == 2
    assert summary["by_keyword"] == {"前往": 2}
    assert summary["candidate_count_histogram"] == {"2": 2}
    assert summary["max_candidates"] == 2


def test_counters_are_per_task_not_process_global() -> None:
    """两个任务各拒一次 -> 各自计数，互不污染（第一屏与工作台可能在同一进程各跑任务）。"""
    store = _Store({"real/daily_training/btn_goto_real": _Asset("前往", "前往", "button", Rect(700, 800, 55, 33))})
    frame = Frame(np.zeros((1080, 1920, 3), np.uint8))
    perc = Perception(frame, texts=[
        OcrHit(text="前往", rect=Rect(400, 805, 50, 30), score=0.99),
        OcrHit(text="前往", rect=Rect(1200, 805, 50, 30), score=0.98),
    ])
    first = _ctx(perc)
    second = _ctx(perc)
    find_control(first, ["前往"], store=store)
    find_control(second, ["前往"], store=store)
    assert first.ambiguity_refusals == 1
    assert second.ambiguity_refusals == 1
