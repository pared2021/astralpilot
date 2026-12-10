"""宝箱开启：小地图视觉探测 + 闭环伺服接近 + 交互。

同类项目没有做"自由探索式开箱"（M7A 的 issue 里明确有用户请求但未实现，
OneDragon 只能沿录制路线走）。本实现的差别在于：
- **不依赖录制路线**：每帧从小地图检测未开启的宝箱光点，实时规划转向与前进；
- **可被打断后自愈**：遇敌进入战斗 -> 打完自动回到开箱流程（因为目标是"当前最近的宝箱"，
  而不是"路线上的第 N 个路点"）；
- **转向比例在线校准**：不同分辨率/灵敏度下 px_per_deg 会自动收敛。
"""

from __future__ import annotations

from typing import Any

from astralpilot.core.exceptions import TaskTimeoutError
from astralpilot.core.types import Action, ActionKind, Decision, TaskStatus
from astralpilot.perception.assets import AssetStore
from astralpilot.tasks.base import SubGoal, Task, TaskContext
from astralpilot.tasks.common import advance_dialog, click_control, close_overlay, enter_world, has_control, mark, read_number, seen, skip_cutscene, wait_decision

KW_OPEN = ["开启宝箱", "开启", "搜索", "调查", "宝箱"]
KW_BATTLE_AUTO = ["自动战斗", "自动"]


class ChestTask(Task):
    id = "chest"
    cn_name = "宝箱开启"
    description = "在大世界中自动探测并开启宝箱（视觉伺服，不依赖录制路线）"
    relevant_screens = (
        "world", "interact_prompt", "chest_reward", "battle", "battle_victory",
        "loading", "popup", "map", "reward_popup", "dialog", "cutscene",
    )

    def __init__(self, options: dict[str, Any] | None = None, store: AssetStore | None = None,
                 navigator: Any = None) -> None:
        super().__init__(options)
        self.store = store
        self.navigator = navigator
        o = self.options
        # 0 = 以清单为准（目标提示词 §1：给定清单逐个开启，开启数与清单一致）。
        # >0 = 单次上限（安全阀），此时完成条件取 min(上限, 清单长度)。
        self.target_chests = int(o.get("max_chests_per_run", 0) or 0)
        self.max_explore_steps = int(o.get("max_explore_steps", 260))
        self._opened_at_start: int | None = None
        self._explore_steps = 0
        self._interrupted_by_battle = 0
        self._dialog_steps = 0

    # ------------------------------------------------------------------ #
    def subgoals(self, ctx: TaskContext) -> list[SubGoal]:
        return [
            SubGoal(name="进入大世界", screen_id="world", max_steps=40, timeout=90),
            SubGoal(name="探测并开启宝箱",
                    predicate=lambda c: self._opened(c) >= self._chest_target(self._total(c)),
                    # 步数上限必须覆盖"探索预算(仅 world 步) + 打断开销(战斗/对话/结算/加载)。
                    # 曾只 +60：seed=1 打断 ~70 步，320 步上限先于 260 世界步预算触顶，
                    # 12 箱全开却判"子目标未达成"（e2e 2/5）。+200 留 ~2.8× 实测打断余量。
                    max_steps=self.max_explore_steps + 200, timeout=900,
                    description="小地图探测宝箱 -> 伺服接近 -> 交互开启"),
            SubGoal(name="收尾", predicate=lambda c: True, max_steps=5, timeout=20, optional=True),
        ]

    def is_complete(self, ctx: TaskContext) -> bool:
        opened = self._opened(ctx)
        total = self._total(ctx)
        return opened >= self._chest_target(total)

    def _chest_target(self, total: int | None) -> int:
        """完成条件。

        - **有清单**：以清单为准（目标提示词 §1：逐个开完，开启数与清单一致）；
          显式配置了单次上限时取二者较小，差额在指标里如实报出。
        - **无清单**：用单次上限兜底（显式值，未显式配置时用内置 10），
          避免在不知道还剩多少的情况下无限开箱。
        """
        if total:
            if self.target_chests:
                return min(self.target_chests, int(total))
            return int(total)
        return int(self.target_chests or 10)

    def _opened(self, ctx: TaskContext) -> int:
        return int(ctx.progress.get("chests_opened", 0) or 0)

    def _total(self, ctx: TaskContext) -> int | None:
        v = ctx.progress.get("chests_total")
        return int(v) if isinstance(v, int) and v > 0 else None

    # ------------------------------------------------------------------ #
    def parse_progress(self, ctx: TaskContext) -> dict[str, Any]:
        out: dict[str, Any] = {}
        # 事件计数：每看到一次开箱结算就 +1（比 OCR 更可靠）
        if ctx.screen_id == "chest_reward" and not seen(ctx, "_in_chest_reward"):
            n = int(ctx.progress.get("chests_opened", 0) or 0) + 1
            out["chests_opened"] = n
            out["_in_chest_reward"] = True
        elif ctx.screen_id != "chest_reward":
            out["_in_chest_reward"] = False
        # OCR 兜底：界面上若直接写了 "宝箱 3/12" 就用它
        n = read_number(ctx, ["宝箱"], default=None)
        if n is not None and n >= 0:
            out["chests_opened_ocr"] = n
            out["chests_opened"] = max(int(out.get("chests_opened", 0) or 0), n)
        return out

    # ------------------------------------------------------------------ #
    def handle_screen(self, ctx: TaskContext) -> Decision | None:
        sid = ctx.screen_id

        if sid in ("chest_reward", "reward_popup"):
            return close_overlay(ctx, self.store) or wait_decision(0.4, "等待开箱结算", ctx)

        if sid == "battle":
            self._interrupted_by_battle += 1
            if not seen(ctx, "_auto_battle_on"):
                d = click_control(ctx, KW_BATTLE_AUTO, reason="开启自动战斗（开箱被打断）", store=self.store)
                if d:
                    mark(ctx, "_auto_battle_on", True)
                    return d
            return wait_decision(0.8, "战斗中，等待结束", ctx)

        if sid == "battle_victory":
            mark(ctx, "_auto_battle_on", False)
            return Decision(action=Action.click(960, 600, reason="战斗胜利，继续开箱"), screen_id=sid,
                            confidence=ctx.confidence, reason="战斗胜利，回到开箱流程",
                            source="task", task_id=ctx.task_id)

        if sid == "loading":
            return wait_decision(0.5, "等待加载", ctx)

        if sid == "dialog":
            self._dialog_steps += 1
            return advance_dialog(ctx, self._dialog_steps, store=self.store)

        if sid == "cutscene":
            return skip_cutscene(ctx, self.store)

        if sid == "main_menu":
            return enter_world(ctx, self.store, reason="进入大世界开宝箱")

        if sid in ("world", "interact_prompt"):
            self._explore_steps += 1
            if self._explore_steps >= self.max_explore_steps and not self.is_complete(ctx):
                raise TaskTimeoutError(
                    f"探索预算耗尽：已开启 {self._opened(ctx)}/{self._total(ctx) or '?'} 个宝箱"
                )
            return self._hunt(ctx)
        return None

    # ------------------------------------------------------------------ #
    def _hunt(self, ctx: TaskContext) -> Decision:
        """探测 -> 对准 -> 前进 -> 交互 的闭环。"""
        # 1) 交互提示已出现：直接开
        d = click_control(ctx, KW_OPEN, reason="开启宝箱", exclude=["已开启"], store=self.store)
        if d:
            return d

        nav, snap = self.navigator, ctx.world
        if nav is None or snap is None:
            # 无小地图信息时的退化策略：交互键 + 前进 + 转圈扫描
            if has_control(ctx, ["开启", "调查"], self.store):
                return Decision(action=Action.press("f", reason="交互"), screen_id=ctx.screen_id,
                                confidence=ctx.confidence, reason="退化策略：交互键", source="task",
                                task_id=ctx.task_id)
            return Decision(action=(Action.hold_move(["w"], 0.8, reason="前进搜索")
                                    if ctx.repeated_action(4) else Action.turn(dx=220, reason="转视角搜索")),
                            screen_id=ctx.screen_id, confidence=ctx.confidence,
                            reason="退化策略：无小地图信息，盲搜", source="task", task_id=ctx.task_id)

        # 2) 小地图上有宝箱：伺服接近
        act = nav.approach(snap, "chest")
        if act is not None and act.kind is not ActionKind.NOOP:
            tgt = snap.nearest("chest")
            return Decision(action=act, screen_id=ctx.screen_id, confidence=ctx.confidence,
                            reason=f"视觉伺服接近宝箱（{tgt.dist_px:.0f}px, 方位{tgt.bearing:+.0f}°）"
                            if tgt else "视觉伺服接近宝箱",
                            source="task", task_id=ctx.task_id,
                            alternatives=[f"{t.kind}:{t.dist_px:.0f}px" for t in snap.targets[:4]])

        # 3) 没看到宝箱：系统性探索
        act = nav.explore(snap)
        return Decision(action=act, screen_id=ctx.screen_id, confidence=ctx.confidence,
                        reason=f"小地图未见宝箱（可见目标 {snap.kinds()}），系统性探索 "
                               f"#{self._explore_steps}",
                        source="task", task_id=ctx.task_id)

    def on_start(self, ctx: TaskContext) -> None:
        self._opened_at_start = self._opened(ctx)

    def on_finish(self, ctx: TaskContext, status: TaskStatus) -> None:
        opened = self._opened(ctx)
        self.progress.metrics.update({
            "chests_opened": opened,
            "chests_this_run": opened - (self._opened_at_start or 0),
            "chests_total": self._total(ctx),
            "explore_steps": self._explore_steps,
            "battle_interrupts": self._interrupted_by_battle,
            "navigator": self.navigator.report() if self.navigator else {},
        })
