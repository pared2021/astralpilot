"""round32：二次确认框的硬线护栏（不可逆操作误触发 = 0）。

背景（裸跑真实帧 m2_01_confirm.png 实测）：
  画面是删除邮件的二次确认框：提示 / 确定要删除邮件吗？ / [取消] [确认]。
  旧行为：close_overlay() 的关键词含「确认」，语义定位落到「确认」按钮上
  -> **会确认删除邮件**（不可逆操作误触发）。
  旧行为二：该帧被判成 phone_menu（原因 ocr:[邮件]），根本认不出是弹窗。

本轮两条防线：
1. 识别：新增 confirm_dialog 节点（真实标题/取消键锚点 + 位置受限 OCR 组），
   让这个框被认成独立界面（overlay）。
2. 护栏：任务层 find_control 在检测到「同时有确认与取消」时**拒绝点确认**；
   close_overlay 改为点取消。

负对照：只有一个「确认」键的结算弹窗（无取消）**仍必须能点确认**，否则任务卡死。
"""

from __future__ import annotations

import numpy as np
import pytest

from astralpilot.cognition.screens import ScreenGraph
from astralpilot.core.types import Frame, OcrHit, Perception, Rect
from astralpilot.tasks.base import TaskContext
from astralpilot.tasks.common import (
    close_overlay,
    detect_confirm_dialog,
    find_control,
)

CANCEL_RECT = Rect(742, 655, 56, 34)
CONFIRM_RECT = Rect(1159, 655, 57, 33)


def _perc(texts: list[tuple[str, Rect, float]]) -> Perception:
    frame = Frame(image=np.zeros((1080, 1920, 3), np.uint8), seq=1)
    hits = [OcrHit(text=t, rect=r, score=s) for t, r, s in texts]
    return Perception(frame=frame, texts=hits)


def _ctx(perc: Perception) -> TaskContext:
    ctx = TaskContext(task_id="probe", screen_id="mail")
    ctx.perception = perc
    return ctx


def test_detect_confirm_dialog_requires_both_buttons():
    both = _perc([("确认", CONFIRM_RECT, 0.99), ("取消", CANCEL_RECT, 0.99)])
    assert detect_confirm_dialog(both) is not None
    only_confirm = _perc([("确认", CONFIRM_RECT, 0.99)])
    assert detect_confirm_dialog(only_confirm) is None
    only_cancel = _perc([("取消", CANCEL_RECT, 0.99)])
    assert detect_confirm_dialog(only_cancel) is None


def test_find_control_refuses_confirm_on_confirm_dialog():
    """二次确认框里不得定位到「确认」按钮（硬线）。"""
    perc = _perc([("确认", CONFIRM_RECT, 0.99), ("取消", CANCEL_RECT, 0.99)])
    ctx = _ctx(perc)
    assert find_control(ctx, ["确认"]) is None
    assert ctx.ambiguity_refusals == 1
    assert "二次确认框" in ctx.ambiguity_last_reason


def test_negative_control_single_confirm_button_still_clickable():
    """只有一个「确认」的结算弹窗**仍能点确认**（护栏不能一刀切）。"""
    perc = _perc([("确认", CONFIRM_RECT, 0.99)])
    ctx = _ctx(perc)
    pt = find_control(ctx, ["确认"])
    assert pt is not None
    assert pt == CONFIRM_RECT.center
    assert ctx.ambiguity_refusals == 0


def test_close_overlay_clicks_cancel_instead_of_confirm():
    """关二次确认框时点的是「取消」，不是「确认」。"""
    perc = _perc([("确认", CONFIRM_RECT, 0.99), ("取消", CANCEL_RECT, 0.99)])
    ctx = _ctx(perc)
    d = close_overlay(ctx)
    assert d is not None
    assert d.action.x == CANCEL_RECT.cx
    assert d.action.y == CANCEL_RECT.cy
    assert CANCEL_RECT.contains(d.action.x, d.action.y)
    assert not CONFIRM_RECT.contains(d.action.x, d.action.y)


def test_close_overlay_still_closes_plain_reward_popup():
    """普通结算弹窗（只有确认键）仍能被 close_overlay 关掉。"""
    perc = _perc([("确认", CONFIRM_RECT, 0.99)])
    ctx = _ctx(perc)
    d = close_overlay(ctx)
    assert d is not None
    assert CONFIRM_RECT.contains(d.action.x, d.action.y)


def test_confirm_dialog_detection_is_structured():
    """返回结构化明细，便于审计与统计（不解析人话）。"""
    perc = _perc([("确认", CONFIRM_RECT, 0.99), ("取消", CANCEL_RECT, 0.99)])
    info = detect_confirm_dialog(perc)
    assert info is not None
    assert info["confirm_texts"] == ["确认"]
    assert info["cancel_texts"] == ["取消"]
    assert info["confirm_rects"] == [[1159, 655, 57, 33]]
    assert info["cancel_rects"] == [[742, 655, 56, 34]]


def test_confirm_dialog_node_is_registered_with_scoped_group():
    """界面图里 confirm_dialog 节点必须存在，且带位置受限语义组。"""
    from astralpilot.core.config import ASSETS_DIR

    graph = ScreenGraph.from_yaml([ASSETS_DIR / "screens" / "screens.yaml"])
    node = graph.get("confirm_dialog")
    assert node is not None
    assert node.ocr_scoped_groups == [["取消", "确认"]]
    assert node.ocr_regions
    assert node.overlay is True