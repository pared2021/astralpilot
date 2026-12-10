"""任务抽象：Task = 一串 SubGoal + 每个界面的领域处理器。

引擎只负责"拍-认-想-按"的通用循环；具体业务（每日/主线/宝箱/锄大地）通过：
1. `subgoals()` 声明要依次达成的目标（到达某界面 / 满足某谓词）；
2. `handle_screen()` 注册领域行为（例如在 dialog 界面点第一个选项、在 world 界面做视觉伺服导航）。
这样新增功能不需要改引擎，也不会像同类项目那样把业务逻辑散落在主循环里。
"""

from __future__ import annotations

import abc
import time
from collections import deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable

from astralpilot.core.types import Action, Decision, Perception, ScreenEstimate, TaskProgress, TaskStatus

if TYPE_CHECKING:  # 只在注解里用；实导入会形成 tasks.base→cognition→planner→tasks.base 循环
    from astralpilot.cognition.navigator import WorldSnapshot


@dataclass
class SubGoal:
    name: str
    #: 需要到达的界面（None 表示不关心界面，只关心 predicate）
    screen_id: str | None = None
    #: 完成判定；入参为 TaskContext
    predicate: Callable[["TaskContext"], bool] | None = None
    max_steps: int = 120
    timeout: float = 180.0
    optional: bool = False
    #: 达成时的说明
    description: str = ""
    needs_ocr: bool = False


@dataclass
class TaskContext:
    """任务运行时可见的全部信息（不直接暴露引擎内部）。"""

    task_id: str = ""
    task: Any = None  # 当前 Task 实例，规划器据此调用领域处理器
    subgoal: SubGoal | None = None
    subgoal_index: int = 0
    step_index: int = 0
    screen_id: str = ""
    confidence: float = 0.0
    known: bool = True
    perception: Perception | None = None
    estimate: ScreenEstimate | None = None
    world: WorldSnapshot | None = None
    #: 由识别层解析出的游戏进度（活跃度/体力/宝箱数/章节号…）
    progress: dict[str, Any] = field(default_factory=dict)
    #: 最近若干步的动作与界面，供任务判断"是不是在原地打转"
    history: deque = field(default_factory=lambda: deque(maxlen=64))
    started_at: float = field(default_factory=time.time)
    #: 任务级配置（来自 config.tasks.<id>）
    options: dict[str, Any] = field(default_factory=dict)
    #: 环境真值（仅合成环境可用；真实运行时为空，任务不得依赖它做决策）
    truth: dict[str, Any] = field(default_factory=dict)
    #: 因同名控件歧义而**拒绝点击**的次数（每任务计数，不跨任务污染；硬线相关）
    ambiguity_refusals: int = 0
    #: 最近一次拒绝的原因（人话）
    ambiguity_last_reason: str = ""
    #: 最近一次拒绝的**结构化**明细（便于统计与审计按字段比对）
    ambiguity_last_event: dict[str, Any] = field(default_factory=dict)
    #: 本任务**全部**拒绝事件（用于聚合统计：哪类控件最容易被拒）
    ambiguity_events: list[dict[str, Any]] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)

    def log(self, msg: str) -> None:
        self.messages.append(f"[{time.strftime('%H:%M:%S')}] {msg}")
        if len(self.messages) > 400:
            del self.messages[:100]

    def last_actions(self, n: int = 10) -> list[dict[str, Any]]:
        return list(self.history)[-n:]

    def repeated_action(self, n: int = 8) -> bool:
        recent = [h.get("action_key", "") for h in self.last_actions(n)]
        return len(recent) >= n and len(set(recent)) <= max(1, n // 3)

    def progress_delta(self, key: str, default: int = 0) -> int:
        cur = self.progress.get(key, default)
        prev = getattr(self, "_progress_snapshot", {}).get(key, default)
        return int(cur) - int(prev) if isinstance(cur, int) and isinstance(prev, int) else 0

    def snapshot_progress(self) -> None:
        self._progress_snapshot = dict(self.progress)  # type: ignore[attr-defined]


class Task(abc.ABC):
    """所有自动化任务的基类。"""

    id: str = "task"
    cn_name: str = "任务"
    description: str = ""
    #: 该任务关心的界面（用于收窄模板候选集与 OCR 触发）
    relevant_screens: tuple[str, ...] = ()

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        self.options = dict(options or {})
        self.progress = TaskProgress(task_id=self.id)
        self._t0 = 0.0

    # ------------------------------------------------------------------ #
    @abc.abstractmethod
    def subgoals(self, ctx: TaskContext) -> list[SubGoal]:
        """返回本次运行要依次达成的子目标。可根据当前进度动态生成（断点续跑）。"""

    def is_complete(self, ctx: TaskContext) -> bool:
        """整体完成判定（默认：所有非可选子目标都达成）。"""
        return False

    def handle_screen(self, ctx: TaskContext) -> Decision | None:
        """领域处理器：返回 None 表示交给通用规划器（界面图导航）。"""
        return None

    # ------------------------------------------------------------------ #
    def parse_progress(self, ctx: TaskContext) -> dict[str, Any]:
        """从识别结果里解析进度数字。子类按需覆盖（用 OCR / 模板 / 小地图）。"""
        return {}

    def on_start(self, ctx: TaskContext) -> None:  # noqa: B027
        pass

    def on_subgoal_done(self, ctx: TaskContext, sub: SubGoal) -> None:  # noqa: B027
        pass

    def on_finish(self, ctx: TaskContext, status: TaskStatus) -> None:  # noqa: B027
        pass

    # ------------------------------------------------------------------ #
    def begin(self) -> None:
        self._t0 = time.time()
        self.progress = TaskProgress(task_id=self.id, status=TaskStatus.RUNNING, started_at=self._t0)

    def update_progress(self, percent: float = 0.0, message: str = "",
                        steps_done: int = 0, steps_total: int = 0) -> None:
        self.progress.percent = float(percent)
        if message:
            self.progress.message = message
        self.progress.steps_done = steps_done
        self.progress.steps_total = steps_total

    def finish(self, status: TaskStatus, message: str = "", metrics: dict[str, Any] | None = None) -> None:
        self.progress.status = status
        self.progress.message = message
        self.progress.finished_at = time.time()
        self.progress.percent = 100.0 if status is TaskStatus.SUCCESS else self.progress.percent
        if metrics:
            self.progress.metrics.update(metrics)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "cn_name": self.cn_name,
            "description": self.description,
            "relevant_screens": list(self.relevant_screens),
            "options": self.options,
            "progress": {
                "status": self.progress.status.value,
                "percent": round(self.progress.percent, 2),
                "message": self.progress.message,
                "steps": f"{self.progress.steps_done}/{self.progress.steps_total}",
                "elapsed": round(self.progress.elapsed, 1),
                "metrics": self.progress.metrics,
            },
        }


class CompositeTask(Task):
    """把多个任务串成"一条龙"（借鉴 OneDragon 的 app_list 编排）。"""

    id = "one_dragon"
    cn_name = "一条龙"
    description = "按顺序执行勾选的任务，单个失败不影响后续"

    def __init__(self, children: list[Task], options: dict[str, Any] | None = None) -> None:
        super().__init__(options)
        self.children = children

    def subgoals(self, ctx: TaskContext) -> list[SubGoal]:
        # 组合任务的子目标由引擎逐个 child 驱动，这里返回空
        return []

    def is_complete(self, ctx: TaskContext) -> bool:
        return all(c.progress.status in (TaskStatus.SUCCESS, TaskStatus.SKIPPED) for c in self.children)


def action_key(screen_id: str, name: str) -> str:
    """Q-learning 用的动作键。"""
    return f"{screen_id}::{name}"


def split_action_key(key: str) -> tuple[str, str]:
    if "::" in key:
        a, b = key.split("::", 1)
        return a, b
    return "", key
