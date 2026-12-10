"""锄大地：大世界巡逻刷怪 / 采集 / 顺路开箱。

"锄大地"= 在大世界里反复巡逻，清怪、采集材料、开沿途宝箱。
本实现的目标优先级：**敌人 > 采集点 > 宝箱**（敌人给进度与掉落，且不清怪会被反复打断）。
带时间预算与体力预算，超预算自动收尾。
"""

from __future__ import annotations

import time
from typing import Any

from astralpilot.core.exceptions import TaskTimeoutError
from astralpilot.core.types import Action, ActionKind, Decision, TaskStatus
from astralpilot.perception.assets import AssetStore
from astralpilot.tasks.base import SubGoal, Task, TaskContext
from astralpilot.tasks.common import advance_dialog, click_control, close_overlay, enter_world, mark, read_number, seen, skip_cutscene, wait_decision

KW_BATTLE_AUTO = ["自动战斗", "自动"]
KW_INTERACT = ["采集", "调查", "开启", "搜索"]


class FarmingTask(Task):
    id = "farming"
    cn_name = "锄大地"
    description = "大世界巡逻：清怪、采集材料、顺路开箱，支持时间/体力预算"
    relevant_screens = (
        "world", "interact_prompt", "battle", "battle_victory", "chest_reward",
        "reward_popup", "loading", "map", "stamina_farm", "dialog", "cutscene",
    )

    def __init__(self, options: dict[str, Any] | None = None, store: AssetStore | None = None,
                 navigator: Any = None) -> None:
        super().__init__(options)
        self.store = store
        self.navigator = navigator
        o = self.options
        self.max_minutes = float(o.get("max_minutes", 60))
        self.do_collect = bool(o.get("collect", True))
        self.do_fight = bool(o.get("fight", True))
        self.do_chest = bool(o.get("chest", True))
        self.target_kills = int(o.get("target_kills", 0) or 0)
        self.target_harvests = int(o.get("target_harvests", 0) or 0)
        self._t0 = 0.0
        self._battles = 0
        self._kills_seen = 0
        self._harvests_seen = 0
        self._chests_seen = 0
        self._dialog_steps = 0

    # ------------------------------------------------------------------ #
    def subgoals(self, ctx: TaskContext) -> list[SubGoal]:
        self._t0 = time.time()
        return [
            SubGoal(name="进入大世界", screen_id="world", max_steps=40, timeout=90),
            SubGoal(name="巡逻锄大地",
                    predicate=self._quota_reached,
                    max_steps=1200, timeout=self.max_minutes * 60 + 60,
                    description="按 敌人>采集>宝箱 的优先级视觉伺服巡逻"),
            SubGoal(name="收尾", predicate=lambda c: True, max_steps=5, timeout=20, optional=True),
        ]

    def _quota_reached(self, ctx: TaskContext) -> bool:
        kills = max(self._kills_seen, int(ctx.progress.get("enemies_killed", 0) or 0))
        harvests = max(self._harvests_seen, int(ctx.progress.get("harvests_taken", 0) or 0))
        quotas = [(kills, self.target_kills, "击杀"), (harvests, self.target_harvests, "采集")]
        want = [(got, need, name) for got, need, name in quotas if need]
        if want and all(got >= need for got, need, _ in want):
            ctx.log("配额达成：" + "，".join(f"{name} {got}/{need}" for got, need, name in want))
            return True
        return False

    def is_complete(self, ctx: TaskContext) -> bool:
        return self._quota_reached(ctx)

    def _harvest_reward_evidence(self, ctx: TaskContext) -> bool:
        if ctx.perception is None:
            return False
        text_blob = " ".join(hit.text for hit in ctx.perception.texts)
        item_evidence = "采集材料" in text_blob or "消耗品" in text_blob
        action_evidence = any(
            "采集" in str(item.get("reason") or "")
            for item in list(ctx.history)[-3:]
        )
        return item_evidence and action_evidence

    # ------------------------------------------------------------------ #
    def parse_progress(self, ctx: TaskContext) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if ctx.screen_id == "battle_victory" and not seen(ctx, "_counted_victory"):
            self._kills_seen += 1
            out["enemies_killed"] = int(ctx.progress.get("enemies_killed", 0) or 0) + 1
            out["_counted_victory"] = True
        elif ctx.screen_id != "battle_victory":
            out["_counted_victory"] = False
        if ctx.screen_id == "chest_reward" and not seen(ctx, "_counted_chest"):
            self._chests_seen += 1
            out["chests_opened"] = int(ctx.progress.get("chests_opened", 0) or 0) + 1
            out["_counted_chest"] = True
        elif ctx.screen_id != "chest_reward":
            out["_counted_chest"] = False
        current_harvests = int(ctx.progress.get("harvests_taken", 0) or 0)
        if current_harvests > self._harvests_seen:
            self._harvests_seen = current_harvests
        elif (
            ctx.screen_id == "reward_popup"
            and not seen(ctx, "_counted_harvest")
            and self._harvest_reward_evidence(ctx)
        ):
            self._harvests_seen = max(self._harvests_seen, current_harvests) + 1
            out["harvests_taken"] = self._harvests_seen
            out["_counted_harvest"] = True
        if ctx.screen_id != "reward_popup":
            out["_counted_harvest"] = False
        st = read_number(ctx, ["体力", "开拓力"], default=None)
        if st is not None:
            out["stamina"] = st
        return out

    # ------------------------------------------------------------------ #
    def handle_screen(self, ctx: TaskContext) -> Decision | None:
        if not self.is_complete(ctx):
            if self._t0 and time.time() - self._t0 > self.max_minutes * 60:
                raise TaskTimeoutError(f"时间预算耗尽（{self.max_minutes:.0f} 分钟），任务未完成")
            st = ctx.progress.get("stamina")
            if isinstance(st, int) and st <= 0:
                raise TaskTimeoutError("体力耗尽，任务未完成")
        sid = ctx.screen_id

        if sid in ("chest_reward", "reward_popup"):
            return close_overlay(ctx, self.store) or wait_decision(0.4, "等待结算", ctx)

        if sid == "battle":
            self._battles += 1
            if not seen(ctx, "_auto_battle_on"):
                d = click_control(ctx, KW_BATTLE_AUTO, reason="开启自动战斗", store=self.store)
                if d:
                    mark(ctx, "_auto_battle_on", True)
                    return d
            return wait_decision(0.8, "战斗中", ctx)

        if sid == "battle_victory":
            mark(ctx, "_auto_battle_on", False)
            return Decision(action=Action.click(960, 600, reason="战斗胜利，继续巡逻"), screen_id=sid,
                            confidence=ctx.confidence, reason="战斗胜利，继续巡逻", source="task",
                            task_id=ctx.task_id)

        if sid == "loading":
            return wait_decision(0.5, "等待加载", ctx)

        if sid == "dialog":
            self._dialog_steps += 1
            return advance_dialog(ctx, self._dialog_steps, store=self.store)

        if sid == "cutscene":
            return skip_cutscene(ctx, self.store)

        if sid == "main_menu":
            return enter_world(ctx, self.store, reason="进入大世界锄大地")

        if sid in ("world", "interact_prompt"):
            return self._patrol(ctx)
        return None

    # ------------------------------------------------------------------ #
    def _patrol(self, ctx: TaskContext) -> Decision:
        # 1) 有交互提示就地交互；采集单独标记，供奖励弹窗复核。
        d = click_control(ctx, ["采集"], reason="采集交互", exclude=["已采集"], store=self.store)
        if d:
            return d
        d = click_control(ctx, ["调查", "开启", "搜索"], reason="就地交互",
                          exclude=["已采集", "已开启"], store=self.store)
        if d:
            return d

        nav, snap = self.navigator, ctx.world
        if nav is None or snap is None:
            return Decision(
                action=(Action.hold_move(["w"], 0.9, reason="巡逻前进")
                        if ctx.repeated_action(4) else Action.turn(dx=200, reason="巡逻转向")),
                screen_id=ctx.screen_id, confidence=ctx.confidence,
                reason="退化策略：无小地图信息，按前进+转向巡逻", source="task", task_id=ctx.task_id)

        # 2) 优先级：敌人 > 采集 > 宝箱
        order: list[str] = []
        if self.do_fight:
            order.append("enemy")
        if self.do_collect:
            order.append("harvest")
        if self.do_chest:
            order.append("chest")
        for kind in order:
            act = nav.approach(snap, kind)
            if act is not None and act.kind is not ActionKind.NOOP:
                tgt = snap.nearest(kind)
                return Decision(action=act, screen_id=ctx.screen_id, confidence=ctx.confidence,
                                reason=f"锄大地：伺服接近 {kind}"
                                + (f"（{tgt.dist_px:.0f}px, {tgt.bearing:+.0f}°）" if tgt else ""),
                                source="task", task_id=ctx.task_id,
                                alternatives=[f"{k}:{len(v)}" for k, v in
                                              [(kk, snap.by_kind(kk)) for kk in order]])

        # 3) 视野内没有目标：系统性探索
        act = nav.explore(snap)
        elapsed = time.time() - self._t0
        return Decision(action=act, screen_id=ctx.screen_id, confidence=ctx.confidence,
                        reason=f"锄大地：视野内无目标（{snap.kinds()}），探索中 "
                               f"[{elapsed/60:.1f}/{self.max_minutes:.0f} 分钟]",
                        source="task", task_id=ctx.task_id)

    def on_finish(self, ctx: TaskContext, status: TaskStatus) -> None:
        # 上报的计数必须和子目标判定用同一口径（max(本地计数, 环境进度)）。
        # 以前只报本地计数，比实际少 1：界面会显示"5/6"而实际已打死 6 个。
        self.progress.metrics.update({
            "minutes": round((time.time() - (self._t0 or time.time())) / 60, 2),
            "battles": self._battles,
            "kills": max(self._kills_seen, int(ctx.progress.get("enemies_killed", 0) or 0)),
            "harvests": max(self._harvests_seen, int(ctx.progress.get("harvests_taken", 0) or 0)),
            "chests": max(self._chests_seen, int(ctx.progress.get("chests_opened", 0) or 0)),
            "navigator": self.navigator.report() if self.navigator else {},
        })
