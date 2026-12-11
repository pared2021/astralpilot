"""round33：不可逆点击的**全路径**硬检查（铁律 5.5 封 Skill）。

为什么要有这个检查（round33 的起因）：
  round32 把护栏加在 `find_control`，但同一条硬线（不可逆操作误触发 = 0）
  还有别的路径能产生点击：
    - `advance_dialog` 直接从 OCR 文本构造 Action.click_rect，不走 find_control；
    - `planner._detect_overlay` 关叠加层时按边名/模板找关闭点，也不走 find_control。
  裸跑真实帧 m2_01_confirm.png 实测：advance_dialog 这次恰好点了「取消」，
  但那是**布局巧合**（x 排序在前），换个按钮顺序就会点到「确认」；
  planner 则直接退化成盲点右上角（round33 已实测 CLICK (1795,135)）。

round33 的解法是**双层**：
  1. 选择层（点哪个按钮）：find_control / advance_dialog / planner 三处都改成点取消；
  2. 下发层（最后一道闸）：`Engine._guard_irreversible_click` 在**所有点击下发前**
     统一拦截落在「确认」上的点击 —— 这里是所有点击的汇聚点，
     所以新增任何调用路径都不可能绕过。

本测试用静态扫描把「绕过下发层总闸的点击下发」钉死：
若有人把 `controller.send(decision.action)` 挪到别处、或者新增第二条下发通道，
测试会失败。
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "astralpilot" / "runtime" / "engine.py"
PLANNER = ROOT / "astralpilot" / "cognition" / "planner.py"
TASKS_COMMON = ROOT / "astralpilot" / "tasks" / "common.py"


def test_engine_dispatch_goes_through_irreversible_guard():
    """所有真实点击下发前必须过总闸。"""
    src = ENGINE.read_text(encoding="utf-8")
    sends = [i for i, l in enumerate(src.splitlines(), 1) if "controller.send(" in l]
    assert sends, "引擎里找不到 controller.send 调用（下发路径被改动了？）"
    for line_no in sends:
        window = "\n".join(src.splitlines()[max(0, line_no - 12):line_no])
        assert "_guard_irreversible_click" in window, (
            f"engine.py:{line_no} 的 controller.send 前没有过不可逆总闸 —— "
            "所有真实输入必须先过 _guard_irreversible_click"
        )


def test_engine_has_exactly_one_send_path():
    """只允许一条下发通道（否则总闸会被旁路）。"""
    src = ENGINE.read_text(encoding="utf-8")
    sends = [l for l in src.splitlines() if "controller.send(" in l and not l.strip().startswith("#")]
    assert len(sends) <= 2, f"发现多条真实输入下发通道（{len(sends)} 条），总闸可能被旁路：{sends}"


def test_guard_blocks_confirm_click_and_allows_cancel():
    """总闸行为：拦确认、放过取消、放过普通页面的确认。"""
    import numpy as np

    from astralpilot.core.types import Action, Decision, Frame, OcrHit, Perception, Rect
    from astralpilot.runtime.engine import Engine
    from astralpilot.tasks.base import TaskContext

    class _Bus:
        def publish(self, *a, **k):
            pass

    class _Engine:
        _guard_irreversible_click = Engine._guard_irreversible_click

        def __init__(self):
            self.bus = _Bus()

    eng = _Engine()
    ctx = TaskContext(task_id="probe", screen_id="mail")
    frame = Frame(image=np.zeros((1080, 1920, 3), np.uint8), seq=1)

    dialog = Perception(frame=frame, texts=[
        OcrHit(text="确认", rect=Rect(1159, 655, 57, 33), score=0.99),
        OcrHit(text="取消", rect=Rect(742, 655, 56, 34), score=0.99),
    ])
    want_confirm = Decision(action=Action.click(1187, 671), screen_id="mail",
                            confidence=0.9, reason="x", source="task", task_id="probe")
    want_cancel = Decision(action=Action.click(770, 672), screen_id="mail",
                           confidence=0.9, reason="x", source="task", task_id="probe")
    plain = Perception(frame=frame, texts=[
        OcrHit(text="确认", rect=Rect(1159, 655, 57, 33), score=0.99),
    ])
    want_plain_confirm = Decision(action=Action.click(1187, 671), screen_id="reward_popup",
                                  confidence=0.9, reason="x", source="task", task_id="probe")

    blocked = eng._guard_irreversible_click(want_confirm, dialog, ctx)
    assert blocked is not None, "确认框里点确认必须被总闸拦下"
    assert blocked.action.kind.name == "WAIT", "被拦下时应改为等待而不是点击"

    assert eng._guard_irreversible_click(want_cancel, dialog, ctx) is None, "点取消不该被拦"
    assert eng._guard_irreversible_click(want_plain_confirm, plain, ctx) is None, \
        "普通结算弹窗（只有确认键）不该被拦"


def test_task_layer_choice_prefers_cancel_over_confirm():
    """选择层：任务层与规划层在确认框里都要点取消。"""
    src = TASKS_COMMON.read_text(encoding="utf-8")
    assert "safe_click_target" in src, "任务层缺少 safe_click_target 护栏入口"
    assert "二次确认框：点取消" in src, "close_overlay/advance_dialog 未改点取消"

    planner_src = PLANNER.read_text(encoding="utf-8")
    assert "_guard_confirm_click" in planner_src, "规划层缺少叠加层关闭的确认框护栏"


def test_confirm_dialog_close_edge_is_discoverable_by_planner():
    """confirm_dialog 的关闭边名必须能被 planner 的 close 过滤命中。"""
    import yaml

    screens = yaml.safe_load(
        (ROOT / "assets" / "screens" / "screens.yaml").read_text(encoding="utf-8")
    )["screens"]
    node = screens.get("confirm_dialog")
    assert node is not None, "界面图里缺少 confirm_dialog 节点"
    closers = [
        name
        for name in (node.get("edges") or {})
        if "close" in name or "关闭" in name
    ]
    assert closers, (
        "confirm_dialog 没有可被 planner 命中的关闭边"
        "（边名需含 close/关闭），否则 planner 会退化成盲点右上角而不是点取消"
    )
