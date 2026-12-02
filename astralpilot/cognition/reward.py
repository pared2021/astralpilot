"""奖励估计：真实运行时没有 oracle，必须从可观测的进度信号里推断奖励。

这是"自我迭代"能否成立的关键：没有奖励信号，任何 RL/自训练都是花架子。
信号来源（全部来自截图与识别，不碰内存）：
1. **数值进度**：OCR 读到的活跃度/体力/宝箱计数/章节号发生正向变化；
2. **界面推进**：从界面图的"外围"走向"任务目标界面"，或子目标达成；
3. **交互生效**：点击后画面发生变化（帧差）→ 说明这一下有用；
4. **负信号**：连续多帧无变化（卡死）、同一界面重复点击过多、未知界面、动作执行失败。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from astralpilot.core.logger import get_logger
from astralpilot.core.types import Perception, ScreenEstimate

log = get_logger("reward")


@dataclass
class RewardWeights:
    task_step: float = 1.0
    task_done: float = 10.0
    screen_progress: float = 0.3
    counter_increase: float = 0.8
    effective_click: float = 0.12
    unknown_screen: float = -0.5
    stuck: float = -1.0
    invalid_action: float = -0.2
    loop_repeat: float = -0.4
    low_confidence: float = -0.08


@dataclass
class RewardBreakdown:
    total: float = 0.0
    parts: dict[str, float] = field(default_factory=dict)
    signals: list[str] = field(default_factory=list)

    def add(self, name: str, value: float, note: str = "") -> None:
        if abs(value) < 1e-9:
            return
        self.parts[name] = round(self.parts.get(name, 0.0) + value, 4)
        self.total = round(self.total + value, 4)
        if note:
            self.signals.append(note)


class RewardEstimator:
    """跨帧维护计数器与历史，输出稠密但克制的奖励。"""

    def __init__(self, weights: RewardWeights | None = None,
                 counters: Iterable[str] = (),
                 counter_readers: dict[str, Callable[[Perception], int | None]] | None = None) -> None:
        self.w = weights or RewardWeights()
        self.counter_names = list(counters)
        self.counter_readers = dict(counter_readers or {})
        self.counters: dict[str, int] = {c: 0 for c in self.counter_names}
        self.baseline: dict[str, int] = {}
        self._last_screen: str = ""
        self._screen_streak: int = 0
        self._no_change_streak: int = 0
        self._action_history: list[str] = []
        self._last_progress: dict[str, Any] = {}
        self.cumulative: dict[str, float] = {}
        self.total_reward: float = 0.0

    # ------------------------------------------------------------------ #
    def set_baseline_from(self, progress: dict[str, Any]) -> None:
        """用外部进度字典（GUI/OCR 解析结果）设定基线。"""
        for k, v in progress.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                self.baseline[k] = int(v)
                self.counters[k] = int(v)

    def observe_progress(self, progress: dict[str, Any], breakdown: RewardBreakdown) -> None:
        """对比进度字典的正向变化并计分（真实运行时由 OCR/界面解析产出）。"""
        for k, v in (progress or {}).items():
            if isinstance(v, bool):
                prev = self._last_progress.get(k)
                if v and prev is False:
                    breakdown.add("counter_increase", self.w.counter_increase, f"{k}: False->True")
            elif isinstance(v, (int, float)):
                prev = self._last_progress.get(k)
                if prev is not None and v > prev:
                    breakdown.add("counter_increase", self.w.counter_increase * min(3, int(v - prev)),
                                  f"{k}: {prev}->{v}")
            elif isinstance(v, list):
                prev = self._last_progress.get(k)
                if isinstance(prev, list) and len(v) > len(prev):
                    breakdown.add("counter_increase", self.w.counter_increase * (len(v) - len(prev)),
                                  f"{k}: +{len(v) - len(prev)} 项")
        self._last_progress = dict(progress or {})

    # ------------------------------------------------------------------ #
    def score(
        self,
        est: ScreenEstimate,
        perc: Perception,
        action_key: str,
        frame_changed: bool,
        action_ok: bool,
        subgoal_done: bool = False,
        task_done: bool = False,
        progress: dict[str, Any] | None = None,
        goal_distance: float | None = None,
        prev_goal_distance: float | None = None,
    ) -> RewardBreakdown:
        b = RewardBreakdown()

        if task_done:
            b.add("task_done", self.w.task_done, "任务完成")
        if subgoal_done:
            b.add("task_step", self.w.task_step, "子目标达成")

        if progress:
            self.observe_progress(progress, b)

        # 界面推进：朝目标靠近
        if goal_distance is not None and prev_goal_distance is not None:
            d = prev_goal_distance - goal_distance
            if d > 0.01:
                b.add("screen_progress", self.w.screen_progress * min(3.0, d), f"距目标 -{d:.2f}")
            elif d < -0.5:
                b.add("screen_progress", self.w.screen_progress * max(-2.0, d), f"距目标 +{-d:.2f}（走错方向）")

        # 界面停留
        if est.screen_id == self._last_screen:
            self._screen_streak += 1
        else:
            self._screen_streak = 1
            self._last_screen = est.screen_id
        if self._screen_streak >= 20:
            b.add("loop_repeat", self.w.loop_repeat, f"在 {est.screen_id} 停留 {self._screen_streak} 步")

        # 动作有效性
        if not action_ok:
            b.add("invalid_action", self.w.invalid_action, "动作执行失败")
        elif frame_changed:
            b.add("effective_click", self.w.effective_click, "画面发生变化")
        else:
            self._no_change_streak += 1
            if self._no_change_streak >= 8:
                b.add("stuck", self.w.stuck, f"连续 {self._no_change_streak} 帧画面无变化")
        if frame_changed:
            self._no_change_streak = 0

        # 重复动作
        self._action_history.append(f"{est.screen_id}|{action_key}")
        if len(self._action_history) > 12:
            window = self._action_history[-12:]
            most_common = max(set(window), key=window.count)
            if window.count(most_common) >= 9:
                b.add("loop_repeat", self.w.loop_repeat, f"重复动作 {most_common} x{window.count(most_common)}")

        # 未知界面 / 低置信
        if est.is_unknown:
            b.add("unknown_screen", self.w.unknown_screen, "无法判断当前界面")
        elif est.confidence < 0.5:
            b.add("low_confidence", self.w.low_confidence, f"置信度偏低 {est.confidence:.2f}")

        for k, v in b.parts.items():
            self.cumulative[k] = round(self.cumulative.get(k, 0.0) + v, 4)
        self.total_reward = round(self.total_reward + b.total, 4)
        return b

    # ------------------------------------------------------------------ #
    def reset(self) -> None:
        self._last_screen = ""
        self._screen_streak = 0
        self._no_change_streak = 0
        self._action_history.clear()

    def report(self) -> dict[str, Any]:
        return {
            "total_reward": round(self.total_reward, 4),
            "by_component": dict(sorted(self.cumulative.items(), key=lambda kv: -abs(kv[1]))),
            "counters": dict(self.counters),
            "screen_streak": self._screen_streak,
            "no_change_streak": self._no_change_streak,
            "ts": time.time(),
        }
