"""tasks 包：业务任务集与注册表。"""

from __future__ import annotations

from typing import Any

from astralpilot.core.config import Config
from astralpilot.perception.assets import AssetStore
from astralpilot.tasks.base import CompositeTask, SubGoal, Task, TaskContext, action_key
from astralpilot.tasks.chest import ChestTask
from astralpilot.tasks.daily import DailyTask
from astralpilot.tasks.farming import FarmingTask
from astralpilot.tasks.mainstory import MainStoryTask

REGISTRY: dict[str, type[Task]] = {
    DailyTask.id: DailyTask,
    MainStoryTask.id: MainStoryTask,
    ChestTask.id: ChestTask,
    FarmingTask.id: FarmingTask,
}


def build_task(task_id: str, cfg: Config, store: AssetStore | None = None,
               navigator: Any = None, options: dict[str, Any] | None = None) -> Task:
    """按 id 构造任务，选项来自 config.tasks.<id>。"""
    cls = REGISTRY.get(task_id)
    if cls is None:
        raise KeyError(f"未知任务: {task_id}（可用: {sorted(REGISTRY)}）")
    opts = dict(cfg.get(f"tasks.{task_id}", {}) or {})
    if options:
        opts.update(options)
    kwargs: dict[str, Any] = {"options": opts, "store": store}
    if task_id in ("main_story", "chest", "farming", "daily"):
        kwargs["navigator"] = navigator
    return cls(**kwargs)  # type: ignore[arg-type]


def build_chain(task_ids: list[str], cfg: Config, store: AssetStore | None = None,
                navigator: Any = None) -> list[Task]:
    return [build_task(t, cfg, store, navigator) for t in task_ids if t in REGISTRY]


__all__ = [
    "CompositeTask",
    "SubGoal",
    "Task",
    "TaskContext",
    "action_key",
    "ChestTask",
    "DailyTask",
    "FarmingTask",
    "MainStoryTask",
    "REGISTRY",
    "build_task",
    "build_chain",
]
