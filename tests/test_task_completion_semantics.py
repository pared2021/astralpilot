"""chest/farming 完成语义与奖励计数测试。"""

from __future__ import annotations

import time

import numpy as np
import pytest

from astralpilot.core.exceptions import TaskTimeoutError
from astralpilot.core.types import Frame, OcrHit, Perception, Rect
from astralpilot.tasks.base import TaskContext
from astralpilot.tasks.chest import ChestTask
from astralpilot.tasks.farming import FarmingTask
from astralpilot.tasks.mainstory import MainStoryTask


def _story_context(chapter: int | None, progress: dict | None = None) -> TaskContext:
    texts = [] if chapter is None else [OcrHit(f"第{chapter}章", Rect(0, 0, 100, 30))]
    frame = Frame(np.zeros((8, 8, 3), np.uint8))
    return TaskContext(
        task_id="main_story",
        screen_id="story_complete",
        known=True,
        perception=Perception(frame, texts=texts),
        progress=dict(progress or {"main_story_chapter": 1, "chapters_completed": 0}),
    )


def test_story_complete_repeated_frames_count_once():
    task = MainStoryTask({"max_chapters": 3})
    ctx = _story_context(1)

    for _ in range(3):
        ctx.progress.update(task.parse_progress(ctx))

    assert ctx.progress["main_story_chapter"] == 2
    assert ctx.progress["chapters_completed"] == 1
    assert not task.is_complete(ctx)


def test_story_complete_same_chapter_reentry_does_not_count_again():
    task = MainStoryTask({"max_chapters": 3})
    ctx = _story_context(1)
    ctx.progress.update(task.parse_progress(ctx))

    ctx.screen_id = "world"
    ctx.progress.update(task.parse_progress(ctx))
    ctx.screen_id = "story_complete"
    ctx.progress.update(task.parse_progress(ctx))

    assert ctx.progress["main_story_chapter"] == 2
    assert ctx.progress["chapters_completed"] == 1


def test_story_complete_requires_later_ocr_chapter_to_count_again():
    task = MainStoryTask({"max_chapters": 3})
    ctx = _story_context(1)
    ctx.progress.update(task.parse_progress(ctx))

    ctx.screen_id = "world"
    ctx.perception.texts = [OcrHit("第2章", Rect(0, 0, 100, 30))]
    ctx.progress.update(task.parse_progress(ctx))
    ctx.screen_id = "story_complete"
    ctx.progress.update(task.parse_progress(ctx))
    assert ctx.progress["chapters_completed"] == 2

    ctx.screen_id = "world"
    ctx.perception.texts = [OcrHit("第3章", Rect(0, 0, 100, 30))]
    ctx.progress.update(task.parse_progress(ctx))
    ctx.screen_id = "story_complete"
    ctx.progress.update(task.parse_progress(ctx))

    assert ctx.progress["main_story_chapter"] == 4
    assert ctx.progress["chapters_completed"] == 3
    assert task.is_complete(ctx)


def test_story_complete_handler_does_not_double_count():
    task = MainStoryTask({"max_chapters": 3})
    ctx = _story_context(None)
    ctx.progress.update(task.parse_progress(ctx))

    task.handle_screen(ctx)

    assert ctx.progress["chapters_completed"] == 1


def test_chest_default_target_follows_the_checklist():
    """默认**不设单次数量上限**：完成条件以给定清单为准（目标提示词 §1）。

    旧契约是"默认上限 10 个"，于是清单长于 10 时任务按自己的上限收工，
    却无法满足"开启数与清单一致"。现在数量上限降级为**显式可选**的安全阀
    （max_chests_per_run > 0 才生效），真正兜底的是子目标的探索步数与超时上限。
    """
    assert ChestTask().target_chests == 0

    task = ChestTask()
    done = TaskContext(task_id="chest", progress={"chests_opened": 12, "chests_total": 12})
    assert task.is_complete(done)

    partial = TaskContext(task_id="chest", progress={"chests_opened": 11, "chests_total": 12})
    assert not task.is_complete(partial)


def test_chest_without_checklist_falls_back_to_a_bounded_default():
    """没有清单时不能无限开箱：用内置上限兜底。"""
    task = ChestTask()
    ctx = TaskContext(task_id="chest", progress={"chests_opened": 9})
    assert not task.is_complete(ctx)
    ctx.progress["chests_opened"] = 10
    assert task.is_complete(ctx)


def test_chest_explicit_cap_still_bounds_the_run():
    """显式配置上限时仍然生效（安全阀语义不变）。"""
    task = ChestTask({"max_chests_per_run": 2})
    ctx = TaskContext(task_id="chest", progress={"chests_opened": 2, "chests_total": 5})
    assert task.is_complete(ctx)
    assert task.target_chests == 2


def test_chest_explore_budget_is_not_success():
    task = ChestTask({"max_chests_per_run": 2, "max_explore_steps": 3})
    ctx = TaskContext(task_id="chest", progress={"chests_opened": 0, "chests_total": 5})
    hunt = task.subgoals(ctx)[1]
    task._explore_steps = task.max_explore_steps

    assert not hunt.predicate(ctx)
    assert not task.is_complete(ctx)

    ctx.progress["chests_opened"] = 2
    assert hunt.predicate(ctx)
    assert task.is_complete(ctx)


def test_chest_target_completion_does_not_require_total_count():
    task = ChestTask({"max_chests_per_run": 2})
    ctx = TaskContext(task_id="chest", progress={"chests_opened": 2})

    assert task.is_complete(ctx)


def test_chest_explore_budget_raises_timeout_instead_of_success():
    task = ChestTask({"max_chests_per_run": 2, "max_explore_steps": 3})
    ctx = TaskContext(
        task_id="chest",
        screen_id="world",
        progress={"chests_opened": 0, "chests_total": 5},
    )
    task._explore_steps = task.max_explore_steps - 1

    with pytest.raises(TaskTimeoutError, match="探索预算耗尽"):
        task.handle_screen(ctx)


def test_farming_time_and_stamina_budget_are_not_success():
    task = FarmingTask({"target_kills": 2, "target_harvests": 3, "max_minutes": 1})
    ctx = TaskContext(
        task_id="farming",
        progress={"enemies_killed": 1, "harvests_taken": 2, "stamina": 0},
    )
    patrol = task.subgoals(ctx)[1]
    task._t0 = time.time() - 120

    assert not patrol.predicate(ctx)
    assert not task.is_complete(ctx)

    ctx.progress.update({"enemies_killed": 2, "harvests_taken": 3})
    assert patrol.predicate(ctx)
    assert task.is_complete(ctx)


def test_farming_stamina_budget_raises_timeout_instead_of_success():
    task = FarmingTask({"target_kills": 2, "target_harvests": 3})
    ctx = TaskContext(
        task_id="farming",
        screen_id="world",
        progress={"enemies_killed": 1, "harvests_taken": 2, "stamina": 0},
    )
    task.subgoals(ctx)

    with pytest.raises(TaskTimeoutError, match="体力耗尽"):
        task.handle_screen(ctx)


def test_farming_without_positive_quota_does_not_complete_on_budget():
    task = FarmingTask({"target_kills": 0, "target_harvests": 0, "max_minutes": 1})
    ctx = TaskContext(task_id="farming", progress={})
    patrol = task.subgoals(ctx)[1]
    task._t0 = time.time() - 120

    assert not patrol.predicate(ctx)
    assert not task.is_complete(ctx)


def _farming_reward_context(texts: list[str], progress: dict | None = None) -> TaskContext:
    frame = Frame(np.zeros((8, 8, 3), np.uint8))
    return TaskContext(
        task_id="farming",
        screen_id="reward_popup",
        known=True,
        perception=Perception(
            frame,
            texts=[OcrHit(text, Rect(0, 0, 100, 30)) for text in texts],
        ),
        progress=dict(progress or {}),
    )


def test_farming_generic_reward_popup_does_not_count_as_harvest():
    task = FarmingTask({"target_kills": 0, "target_harvests": 1})
    ctx = _farming_reward_context(["获得物品", "邮件附件 x1"])

    ctx.progress.update(task.parse_progress(ctx))

    assert ctx.progress.get("harvests_taken", 0) == 0
    assert not task.is_complete(ctx)


def test_farming_harvest_reward_requires_action_and_item_evidence():
    task = FarmingTask({"target_kills": 0, "target_harvests": 1})
    ctx = _farming_reward_context(["获得物品", "采集材料 x1"])
    ctx.history.append({"reason": "采集交互"})

    ctx.progress.update(task.parse_progress(ctx))
    ctx.progress.update(task.parse_progress(ctx))

    assert ctx.progress["harvests_taken"] == 1
    assert task.is_complete(ctx)


def test_farming_non_harvest_item_is_not_counted_even_after_harvest_action():
    task = FarmingTask({"target_kills": 0, "target_harvests": 1})
    ctx = _farming_reward_context(["获得物品", "派遣奖励 x4"])
    ctx.history.append({"reason": "采集交互"})

    ctx.progress.update(task.parse_progress(ctx))

    assert ctx.progress.get("harvests_taken", 0) == 0


def test_farming_environment_progress_is_authoritative_without_double_count():
    task = FarmingTask({"target_kills": 0, "target_harvests": 2})
    ctx = _farming_reward_context(["获得物品", "星琼 x1"], {"harvests_taken": 1})

    ctx.progress.update(task.parse_progress(ctx))

    assert task._harvests_seen == 1
    assert ctx.progress["harvests_taken"] == 1


def test_farming_patrol_labels_harvest_interaction():
    task = FarmingTask()
    ctx = _farming_reward_context(["采集"])
    ctx.screen_id = "interact_prompt"

    decision = task.handle_screen(ctx)

    assert decision is not None
    assert decision.reason == "采集交互"



