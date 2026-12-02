"""打断界面（dialog/cutscene）必须被每个大世界任务确定性处理。

回归背景：repeat18 中 seed=2 rep1 在 dialog 空转 234 帧烧穿步数上限（9/10），
根因是 chest/farming 的 handle_screen 无 dialog 分支、落给带随机探索的 Q 策略。
"""

from __future__ import annotations

from astralpilot.core.config import Config
from astralpilot.core.types import ActionKind
from astralpilot.tasks.base import TaskContext
from astralpilot.tasks.chest import ChestTask
from astralpilot.tasks.farming import FarmingTask


def test_chest_and_farming_handle_dialog_and_cutscene() -> None:
    for task in (ChestTask(), FarmingTask()):
        ctx = TaskContext(task_id=task.id, task=task)
        ctx.screen_id = "dialog"
        d = task.handle_screen(ctx)
        assert d is not None, f"{task.id} 必须处理 dialog"
        assert d.action.kind is ActionKind.CLICK
        assert d.source == "task"
        ctx.screen_id = "cutscene"
        d = task.handle_screen(ctx)
        assert d is not None, f"{task.id} 必须处理 cutscene"
        assert d.action.kind is ActionKind.CLICK


def test_engine_seed_default_is_deterministic() -> None:
    assert Config.load().get("engine.seed") == 0