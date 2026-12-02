"""daily 全流程集成回归：真实引擎 + 合成环境，断言环境真值（不是机器人自报）。

固化的失败：曾"点了领取按钮就标记 daily_reward_claimed"（按钮禁用时假成功），
以及实训活跃度只能靠面板逐条点「前往」获得（世界活动不折算，实测 260 步 points=0）。
所以这里只信 env.progress：points==500 且 claimed==True 才算过。
"""

from __future__ import annotations

import numpy as np
import pytest
from unittest.mock import Mock

from astralpilot.core.types import Action, ActionKind, Decision, Frame, OcrHit, Perception, Rect
from astralpilot.perception.fusion import PerceptionConfig, PerceptionEngine
from astralpilot.runtime.bootstrap import build_stack
from astralpilot.tasks.base import SubGoal, TaskContext
from astralpilot.tasks.daily import DailyTask
from astralpilot.tasks import build_task

OVERRIDES = {
    "capture.backend": "synthetic", "action.backend": "mock",
    "capture.fps_limit": 0, "engine.tick_interval": 0.0,
    "perception.nn.enabled": False, "perception.ocr.enabled": True,
    "learning.enabled": False, "learning.db_path": "data/_test_daily.db",
    "engine.max_steps_per_task": 150, "engine.max_steps_per_subgoal": 150,
    "safety.max_runtime_hours": 24.0,
}


@pytest.fixture(scope="module")
def daily_run(tmp_path_factory):
    from mockgame.env import MockHSREnv

    directory = tmp_path_factory.mktemp("daily")
    overrides = dict(OVERRIDES)
    overrides.update({
        "learning.db_path": str(directory / "experience.db"),
        "engine.frame_dump_dir": str(directory / "frames"),
        "app.log_file": str(directory / "run.log"),
    })
    env = MockHSREnv(seed=0, width=1920, height=1080, scenario="daily")
    env.reset()
    stack = build_stack(env=env, overrides=overrides)
    try:
        task = build_task("daily", stack["cfg"], store=stack["store"], navigator=stack["navigator"])
        prog = stack["engine"].run_task(task, max_steps=150)
        yield env, prog
    finally:
        stack["experience"].close()


def test_daily_claims_training_reward(daily_run) -> None:
    env, prog = daily_run
    p = env.progress
    assert prog.status.value == "success", prog.message
    assert p["daily_training_points"] == 500, "实训活跃度必须靠面板「前往」逐条攒满"
    assert p["daily_reward_claimed"] is True, "必须以环境真值为准，不接受机器人自报"


def test_daily_signin_mail_assign(daily_run) -> None:
    env, _ = daily_run
    p = env.progress
    assert p["signed_in_days"] >= 1
    assert p["mails_claimed"] >= 1
    assert p["assign_claimed"] is True and p["assign_dispatched"] is True


def test_daily_is_cheap(daily_run) -> None:
    """面板路线应当远快于旧的世界活动路线（旧路线 282 步仍拿不到奖励）。"""
    env, _ = daily_run
    assert env.progress["total_steps"] <= 90, f"步数膨胀: {env.progress['total_steps']}"


def _context(screen_id, texts=(), progress=None, subgoal=None):
    frame = Frame(np.zeros((8, 8, 3), np.uint8))
    perc = Perception(frame, texts=[OcrHit(text, Rect(100, 100 + i * 30, 120, 25))
                                   for i, text in enumerate(texts)])
    return TaskContext(task_id="daily", screen_id=screen_id, perception=perc,
                       progress=dict(progress or {}), subgoal=subgoal)


@pytest.mark.parametrize("screen_id,progress", [
    ("sign_in", {}), ("mail", {}), ("assign", {}),
    ("assign", {"assign_claimed": True}),
])
@pytest.mark.parametrize("has_button", [False, True])
def test_daily_does_not_complete_without_result(monkeypatch, screen_id, progress, has_button):
    task = DailyTask()
    ctx = _context(screen_id, progress=progress)
    click = Decision(Action.click(10, 10), screen_id, 1.0) if has_button else None
    monkeypatch.setattr("astralpilot.tasks.daily.click_control", Mock(return_value=click))
    ctx.progress.update(task.parse_progress(ctx))
    decision = task.handle_screen(ctx)
    assert ctx.progress == progress
    assert decision.action.kind is (ActionKind.CLICK if has_button else ActionKind.WAIT)
    assert not task.is_complete(ctx)


@pytest.mark.parametrize("screen_id,texts,expected", [
    ("sign_in", ["已签到"], {"signed_in": True}),
    ("sign_in", ["已完成"], {}),
    ("mail", ["已领取"], {"mail_claimed": True}),
    ("assign", ["已完成"], {}),
    ("assign", ["已领取"], {"assign_claimed": True}),
    ("assign", ["已派遣"], {"assign_dispatched": True}),
    ("assign", ["已领取", "已派遣"], {"assign_claimed": True, "assign_dispatched": True}),
    ("daily_training", ["100/500", "已完成"], {"daily_points": 100}),
    ("daily_training", ["500/500"], {"daily_points": 500, "training_done": True}),
    ("daily_training", ["已领取"], {"training_done": True, "daily_reward_claimed": True}),
    ("reward_popup", ["已领取"], {}),
])
def test_daily_result_evidence(screen_id, texts, expected):
    task = DailyTask()
    ctx = _context(screen_id, texts)
    assert task.parse_progress(ctx) == expected
    ctx.known = False
    assert task.parse_progress(ctx) == {}


def test_daily_confirmed_result_returns_without_reclicking(monkeypatch):
    click = Mock()
    monkeypatch.setattr("astralpilot.tasks.daily.click_control", click)
    task = DailyTask()
    for sid, texts in [("sign_in", ["已签到"]), ("mail", ["已领取"]),
                       ("assign", ["已领取", "已派遣"])]:
        ctx = _context(sid, texts)
        ctx.progress.update(task.parse_progress(ctx))
        decision = task.handle_screen(ctx)
        assert decision.action.key == "esc"
    click.assert_not_called()


def test_daily_training_partial_progress_waits():
    task = DailyTask()
    ctx = _context("daily_training", ["100/500", "已完成"],
                   subgoal=SubGoal(name="完成实训条目"))
    ctx.progress.update(task.parse_progress(ctx))
    decision = task.handle_screen(ctx)
    assert decision.action.kind is ActionKind.WAIT
    assert not ctx.progress.get("training_done")


def test_daily_reward_screen_is_not_claim_confirmation():
    task = DailyTask()
    ctx = _context("daily_reward", ["确认"])
    ctx.progress.update(task.parse_progress(ctx))
    decision = task.handle_screen(ctx)
    assert decision.action.kind is ActionKind.CLICK
    assert not ctx.progress.get("daily_reward_claimed")


def test_daily_completion_includes_assign():
    task = DailyTask()
    ctx = _context("main_menu", progress={
        "signed_in": True, "mail_claimed": True, "daily_reward_claimed": True,
    })
    assert not task.is_complete(ctx)
    ctx.progress["assign_claimed"] = True
    assert not task.is_complete(ctx)
    ctx.progress["assign_dispatched"] = True
    assert task.is_complete(ctx)
    task = DailyTask({"sign_in": False, "mail": False, "training": False})
    assert task.is_complete(ctx)


def test_daily_result_subgoals_are_required_and_read_ocr():
    task = DailyTask()
    names = {"完成签到", "领取邮件", "派遣领取与重派", "完成实训条目", "领取实训奖励"}
    subs = [sub for sub in task.subgoals(TaskContext()) if sub.name in names]
    assert len(subs) == len(names)
    assert all(sub.needs_ocr and not sub.optional for sub in subs)


def test_daily_result_ocr_does_not_create_interaction_overlay(daily_run):
    _, progress = daily_run
    assert progress.metrics["screen_distribution"].get("interact_prompt", 0) == 0


def test_ocr_does_not_reuse_full_screen_text_for_roi(monkeypatch):
    from astralpilot.perception.ocr import OcrConfig, OcrEngine

    ocr = OcrEngine(OcrConfig(min_interval=1000, preprocess="none"))
    box = np.array([[0, 0], [40, 0], [40, 20], [0, 20]], np.float32)
    run = Mock(side_effect=[
        [(box, "前往调查", 0.99)],
        [(box, "邮件", 0.99)],
        [(box, "强制邮件", 0.99)],
        [(box, "新帧邮件", 0.99)],
    ])
    monkeypatch.setattr(ocr, "_run_raw", run)
    frame = Frame(np.zeros((1080, 1920, 3), np.uint8), seq=1)
    assert ocr.recognize(frame, force=True)[0].text == "前往调查"
    assert ocr.recognize(frame, [Rect(100, 100, 200, 100)])[0].text == "邮件"
    assert run.call_count == 2
    assert ocr.recognize(frame, [Rect(100, 100, 200, 100)])[0].text == "邮件"
    assert run.call_count == 2
    assert ocr.recognize(frame, [Rect(100, 100, 200, 100)], force=True)[0].text == "强制邮件"
    assert run.call_count == 3
    next_frame = Frame(frame.image, seq=2)
    assert ocr.recognize(next_frame, [Rect(100, 100, 200, 100)])[0].text == "新帧邮件"
    assert run.call_count == 4


def test_perception_forces_current_frame_ocr():
    ocr = Mock()
    ocr.cfg.enabled = True
    ocr.recognize.return_value = []
    nn = Mock(ready=False)
    perception = PerceptionEngine(Mock(), Mock(), matcher=Mock(), ocr=ocr, nn=nn,
                                  config=PerceptionConfig(enable_template=False, enable_nn=False))
    frame = Frame(np.zeros((8, 8, 3), np.uint8))
    perception.perceive(frame, need_ocr=True)
    ocr.recognize.assert_called_once_with(frame, None, force=True)


def _estimate_real_screen_ocr(texts):
    from pathlib import Path

    from astralpilot.cognition.screens import ScreenGraph
    from astralpilot.cognition.state import StateEstimator

    graph = ScreenGraph.from_yaml([
        Path(__file__).resolve().parents[1] / "assets/screens/screens.yaml",
    ])
    perception = Perception(
        Frame(np.zeros((1080, 1920, 3), np.uint8)),
        texts=[OcrHit(text, Rect(100, 100 + i * 30, 180, 25), score=0.99)
               for i, text in enumerate(texts)],
    )
    return StateEstimator(graph).estimate(perception)


def test_event_page_goto_text_is_not_daily_training():
    estimate = _estimate_real_screen_ocr([
        "前往装备", "活动说明", "剧场版绒绒号：欢闹厨房", "奖励进度：15%",
    ])
    assert estimate.screen_id != "daily_training", estimate.reason


def test_daily_training_specific_text_still_identifies_screen():
    estimate = _estimate_real_screen_ocr(["每日实训", "活跃度", "领取奖励"])
    assert estimate.screen_id == "daily_training", estimate.reason
