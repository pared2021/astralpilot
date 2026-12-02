"""主线推进：对话自动推进 + 过场跳过 + 自动战斗 + 章节推进。

这是同类项目（M7A / StarRailCopilot / OneDragon）**都没有实现**的功能。
难点在于剧情是"非结构化流程"：对话轮数不定、中途插入过场与战斗、选项分支影响后续。
本实现的处理方式：
- 用**视觉伺服**走到主线目标点（小地图金色标记），而不是录制坐标路线；
- 对话界面按"有选项就选第一个/指定关键词，无选项就点空白推进"的策略推进，并统计推进次数；
- 过场动画一律尝试跳过；战斗一律开自动战斗并等待结算；
- 章节完成由 OCR 读到的章节号变化 + `story_complete` 界面事件共同确认。
"""

from __future__ import annotations

from typing import Any

from astralpilot.core.types import Action, ActionKind, Decision, TaskStatus
from astralpilot.perception.assets import AssetStore
from astralpilot.tasks.base import SubGoal, Task, TaskContext
from astralpilot.tasks.common import advance_dialog, click_control, close_overlay, enter_world, has_control, mark, read_number, seen, skip_cutscene, wait_decision

KW_OBJECTIVE = ["继续任务", "主线", "任务", "调查", "前往", "objective", "quest"]
KW_DIALOG_NEXT = ["继续", "下一步"]
KW_BATTLE_AUTO = ["自动战斗", "自动", "auto"]
KW_CHAPTER = ["第", "章", "章节"]


class MainStoryTask(Task):
    id = "main_story"
    cn_name = "主线推进"
    description = "自动推进主线剧情：走任务点、对话、跳过过场、自动战斗、章节结算"
    relevant_screens = (
        "main_menu", "world", "interact_prompt", "dialog", "cutscene",
        "battle", "battle_victory", "story_complete", "loading", "reward_popup",
    )

    def __init__(self, options: dict[str, Any] | None = None, store: AssetStore | None = None,
                 navigator: Any = None) -> None:
        super().__init__(options)
        self.store = store
        self.navigator = navigator
        o = self.options
        # 章节数默认取合成环境的剧情深度（3 章）。曾默认 99，于是通关后仍然
        # 排下"推进第4章"…永不满足的子目标，机器人在世界里游荡到 GameStuckError 死循环。
        self.max_chapters = int(o.get("max_chapters", 3))
        self.prefer_options = list(o.get("prefer_options", []))
        self.skip_cutscene = bool(o.get("skip_cutscene", True))
        self.auto_battle = bool(o.get("auto_battle", True))
        self._dialog_steps = 0
        self._battles = 0

    # ------------------------------------------------------------------ #
    def subgoals(self, ctx: TaskContext) -> list[SubGoal]:
        start = int(ctx.progress.get("main_story_chapter", 1) or 1)
        target = min(self.max_chapters, start + self.max_chapters - 1)
        subs = [SubGoal(name="回到大世界", screen_id="world", max_steps=40, timeout=90)]
        for ch in range(start, target + 1):
            subs.append(SubGoal(
                name=f"推进第{ch}章",
                predicate=lambda c, n=ch: int(c.progress.get("main_story_chapter", 1) or 1) > n
                or seen(c, "main_story_finished"),
                max_steps=180, timeout=420,
                description=f"完成第 {ch} 章的对话/过场/战斗",
            ))
        subs.append(SubGoal(name="主线收尾", predicate=lambda c: seen(c, "main_story_finished"),
                            max_steps=30, timeout=90, optional=True))
        return subs

    def is_complete(self, ctx: TaskContext) -> bool:
        return bool(seen(ctx, "main_story_finished")) or \
            int(ctx.progress.get("main_story_chapter", 1) or 1) > self.max_chapters

    # ------------------------------------------------------------------ #
    def parse_progress(self, ctx: TaskContext) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if not ctx.known:
            return out
        ch = read_number(ctx, KW_CHAPTER, default=None)
        valid_ch = ch if ch is not None and 0 < ch < 200 else None
        if ctx.screen_id == "story_complete":
            last_counted = ctx.progress.get("_story_complete_counted_chapter")
            should_count = last_counted is None or (
                valid_ch is not None and valid_ch > int(last_counted)
            )
            if should_count and not seen(ctx, "_in_story_complete"):
                current = int(ctx.progress.get("main_story_chapter", 1) or 1)
                completed = valid_ch if valid_ch is not None else current
                out["main_story_chapter"] = max(current, completed + 1)
                out["chapters_completed"] = int(ctx.progress.get("chapters_completed", 0) or 0) + 1
                out["_story_complete_counted_chapter"] = completed
            out["_in_story_complete"] = True
        else:
            out["_in_story_complete"] = False
            if valid_ch is not None:
                current = int(ctx.progress.get("main_story_chapter", 1) or 1)
                out["main_story_chapter"] = max(current, valid_ch)
        if has_control(ctx, ["主线任务全部完成", "剧情已完成", "全部完成"], self.store):
            out["main_story_finished"] = True
        return out

    # ------------------------------------------------------------------ #
    def handle_screen(self, ctx: TaskContext) -> Decision | None:  # noqa: C901
        sid = ctx.screen_id

        if sid in ("reward_popup", "chest_reward", "daily_reward"):
            return close_overlay(ctx, self.store) or wait_decision(0.4, "等待结算", ctx)

        if sid == "story_complete":
            d = click_control(ctx, ["继续", "确认", "点击空白"], reason="章节完成，继续", store=self.store)
            return d or Decision(action=Action.click(960, 600, reason="点击空白继续"), screen_id=sid,
                                 confidence=ctx.confidence, reason="章节完成，点击空白继续",
                                 source="task", task_id=ctx.task_id)

        if sid == "dialog":
            self._dialog_steps += 1
            return advance_dialog(ctx, self._dialog_steps, store=self.store,
                                  prefer_options=self.prefer_options)

        if sid == "cutscene":
            if self.skip_cutscene:
                return skip_cutscene(ctx, self.store)
            return wait_decision(1.0, "播放过场动画", ctx)

        if sid == "battle":
            if self.auto_battle and not seen(ctx, "_auto_battle_on"):
                d = click_control(ctx, KW_BATTLE_AUTO, reason="开启自动战斗", store=self.store)
                if d:
                    mark(ctx, "_auto_battle_on", True)
                    return d
            return wait_decision(0.8, "等待自动战斗推进", ctx)

        if sid == "battle_victory":
            self._battles += 1
            mark(ctx, "_auto_battle_on", False)
            mark(ctx, "battles_won", int(ctx.progress.get("battles_won", 0) or 0) + 1)
            return Decision(action=Action.click(960, 600, reason="战斗胜利，点击继续"), screen_id=sid,
                            confidence=ctx.confidence, reason="战斗胜利结算，点击继续",
                            source="task", task_id=ctx.task_id)

        if sid == "main_menu":
            return enter_world(ctx, self.store, reason="进入大世界推进主线")

        if sid in ("world", "interact_prompt"):
            return self._navigate_world(ctx)

        if sid == "loading":
            return wait_decision(0.5, "等待加载", ctx)
        return None

    # ------------------------------------------------------------------ #
    def _navigate_world(self, ctx: TaskContext) -> Decision | None:
        """在大世界里走向主线目标点并交互。"""
        # 1) 已有交互提示：直接交互
        d = click_control(ctx, KW_OBJECTIVE, reason="与主线目标交互", store=self.store)
        if d:
            return d
        if ctx.perception is not None and has_control(ctx, ["开启", "调查", "对话"], self.store):
            return click_control(ctx, ["调查", "对话", "开启"], reason="交互", store=self.store) \
                or Decision(action=Action.press("f", reason="交互键"), screen_id=ctx.screen_id,
                            confidence=ctx.confidence, reason="用交互键触发主线", source="task",
                            task_id=ctx.task_id)

        # 2) 视觉伺服走向目标标记
        nav = self.navigator
        snap = ctx.world
        if nav is not None and snap is not None:
            for kind in ("objective", "chest", "npc"):
                act = nav.approach(snap, kind)
                if act is not None and act.kind is not ActionKind.NOOP:
                    return Decision(action=act, screen_id=ctx.screen_id, confidence=ctx.confidence,
                                    reason=f"主线：视觉伺服接近 {kind}", source="task",
                                    task_id=ctx.task_id)
            act = nav.explore(snap)
            return Decision(action=act, screen_id=ctx.screen_id, confidence=ctx.confidence,
                            reason="主线：未发现目标标记，系统性探索", source="task", task_id=ctx.task_id)

        # 3) 没有导航器可用时的退化策略：交互键 + 前进
        if ctx.repeated_action(6):
            return Decision(action=Action.hold_move(["w"], 0.8, reason="前进寻找主线目标"),
                            screen_id=ctx.screen_id, confidence=ctx.confidence,
                            reason="退化策略：前进寻找主线目标", source="task", task_id=ctx.task_id)
        return Decision(action=Action.press("f", reason="尝试交互"), screen_id=ctx.screen_id,
                        confidence=ctx.confidence, reason="退化策略：尝试交互键", source="task",
                        task_id=ctx.task_id)

    def on_finish(self, ctx: TaskContext, status: TaskStatus) -> None:
        self.progress.metrics.update({
            "dialog_steps": self._dialog_steps,
            "battles": self._battles,
            "chapter": ctx.progress.get("main_story_chapter"),
            "finished": bool(seen(ctx, "main_story_finished")),
        })
