"""每日任务：按界面结果确认签到、邮件、派遣与实训奖励。"""

from __future__ import annotations

from typing import Any

from astralpilot.core.types import Action, Decision, TaskStatus
from astralpilot.perception.assets import AssetStore
from astralpilot.tasks.base import SubGoal, Task, TaskContext
from astralpilot.tasks.common import (
    click_control,
    close_overlay,
    has_control,
    mark,
    read_number,
    seen,
    wait_decision,
)

# 英文 sign 会命中 assign，控件关键词只使用中文全词。
KW_TRAINING = ["每日实训", "实训"]
KW_MAIL = ["邮件"]
KW_ASSIGN = ["派遣", "委托"]
KW_SIGNIN = ["签到"]
KW_PHONE = ["手机"]
KW_TASKS = ["任务"]
KW_GOTO = ["前往"]
KW_CLAIM = ["领取奖励"]


class DailyTask(Task):
    id = "daily"
    cn_name = "每日任务"
    description = "签到、邮件一键领取、派遣领取与重派、每日实训活跃度奖励"
    relevant_screens = (
        "main_menu", "phone_menu", "task_menu", "daily_training", "daily_reward", "mail",
        "assign", "sign_in", "reward_popup", "popup", "loading",
    )

    def __init__(self, options: dict[str, Any] | None = None, store: AssetStore | None = None,
                 navigator: Any = None) -> None:
        super().__init__(options)
        self.store = store
        self.navigator = navigator
        o = self.options
        self.want_signin = bool(o.get("sign_in", True))
        self.want_mail = bool(o.get("mail", True))
        self.want_assign = bool(o.get("assign", True))
        self.want_training = bool(o.get("training", True))
        self.target_points = int(o.get("training_points", 500))

    def subgoals(self, ctx: TaskContext) -> list[SubGoal]:
        subs: list[SubGoal] = [SubGoal(name="回到主界面", screen_id="main_menu", max_steps=25, timeout=60)]
        if self.want_signin:
            subs.append(SubGoal(name="打开签到", screen_id="sign_in", max_steps=30, timeout=60))
            subs.append(SubGoal(name="完成签到", predicate=lambda c: seen(c, "signed_in"),
                                max_steps=20, timeout=60, needs_ocr=True))
        if self.want_mail:
            subs.append(SubGoal(name="打开邮件", screen_id="mail", max_steps=30, timeout=60))
            subs.append(SubGoal(name="领取邮件", predicate=lambda c: seen(c, "mail_claimed"),
                                max_steps=20, timeout=60, needs_ocr=True))
        if self.want_assign:
            subs.append(SubGoal(name="打开派遣", screen_id="assign", max_steps=30, timeout=60))
            subs.append(SubGoal(name="派遣领取与重派",
                                predicate=lambda c: seen(c, "assign_claimed") and seen(c, "assign_dispatched"),
                                max_steps=25, timeout=60, needs_ocr=True))
        if self.want_training:
            subs.append(SubGoal(name="打开每日实训", screen_id="daily_training", max_steps=30, timeout=60))
            subs.append(SubGoal(
                name="完成实训条目",
                predicate=lambda c: seen(c, "training_done")
                or int(c.progress.get("daily_points", 0) or 0) >= self.target_points,
                max_steps=80, timeout=180, needs_ocr=True,
                description="逐条完成实训，确认活跃度达标"))
            subs.append(SubGoal(name="领取实训奖励",
                                predicate=lambda c: seen(c, "daily_reward_claimed"),
                                max_steps=25, timeout=60, needs_ocr=True))
        subs.append(SubGoal(name="收尾回主界面", screen_id="main_menu", max_steps=30, timeout=60, optional=True))
        return subs

    def is_complete(self, ctx: TaskContext) -> bool:
        need = []
        if self.want_signin:
            need.append("signed_in")
        if self.want_mail:
            need.append("mail_claimed")
        if self.want_assign:
            need.extend(["assign_claimed", "assign_dispatched"])
        if self.want_training:
            need.append("daily_reward_claimed")
        return bool(need) and all(seen(ctx, k) for k in need)

    def parse_progress(self, ctx: TaskContext) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if not ctx.known:
            return out
        if ctx.screen_id == "daily_training":
            pts = read_number(ctx, ["活跃度", "实训进度", "/500"], default=None)
            if pts is not None:
                out["daily_points"] = pts
                if pts >= self.target_points:
                    out["training_done"] = True
            if has_control(ctx, ["已领取"], self.store):
                out["training_done"] = True
                out["daily_reward_claimed"] = True
        if ctx.screen_id == "sign_in" and has_control(ctx, ["已签到"], self.store):
            out["signed_in"] = True
        if ctx.screen_id == "mail":
            mails = read_number(ctx, ["未读邮件", "邮件"], default=None)
            if mails is not None:
                out["unread_mails"] = mails
            if has_control(ctx, ["已领取"], self.store):
                out["mail_claimed"] = True
        if ctx.screen_id == "assign":
            if has_control(ctx, ["已领取"], self.store):
                out["assign_claimed"] = True
            if has_control(ctx, ["已派遣"], self.store):
                out["assign_dispatched"] = True
        return out

    def handle_screen(self, ctx: TaskContext) -> Decision | None:
        sid = ctx.screen_id
        if sid in ("reward_popup", "daily_reward", "chest_reward"):
            return close_overlay(ctx, self.store) or wait_decision(0.4, "结算界面无按钮，等待", ctx)

        if sid == "main_menu":
            return click_control(ctx, KW_PHONE, reason="打开手机菜单", store=self.store)

        if sid == "phone_menu":
            sub = ctx.subgoal.name if ctx.subgoal else ""
            if "签到" in sub:
                return click_control(ctx, KW_SIGNIN, reason="进入签到", store=self.store)
            if "邮件" in sub:
                return click_control(ctx, KW_MAIL, reason="进入邮件", store=self.store)
            if "派遣" in sub:
                return click_control(ctx, KW_ASSIGN, reason="进入派遣", store=self.store)
            if "实训" in sub or "活跃" in sub:
                return click_control(ctx, KW_TRAINING, reason="进入每日实训", store=self.store) or click_control(
                    ctx, KW_TASKS, reason="打开真实任务菜单", store=self.store,
                )
            return click_control(ctx, KW_TRAINING + KW_SIGNIN + KW_MAIL + KW_ASSIGN,
                                 reason="进入任一日常入口", store=self.store)

        if sid == "task_menu":
            return wait_decision(0.5, "真实任务页已识别；每日实训入口尚未验证，请手动操作", ctx)

        if sid == "sign_in":
            if seen(ctx, "signed_in"):
                return Decision(action=Action.press("esc", reason="已签到，返回"), screen_id=sid,
                                confidence=ctx.confidence, reason="签到结果已确认，返回", source="task",
                                task_id=ctx.task_id)
            d = click_control(ctx, ["签到", "立即签到"], reason="签到",
                              exclude=["已签到", "每日签到"], store=self.store)
            return d or wait_decision(0.4, "未确认签到结果，等待复核", ctx)

        if sid == "mail":
            if seen(ctx, "mail_claimed"):
                return Decision(action=Action.press("esc", reason="邮件已领取，返回"), screen_id=sid,
                                confidence=ctx.confidence, reason="邮件领取结果已确认，返回", source="task",
                                task_id=ctx.task_id)
            d = click_control(ctx, ["一键领取", "全部领取", "领取"], reason="邮件一键领取",
                              exclude=["已领取"], store=self.store)
            return d or wait_decision(0.4, "未确认邮件领取结果，等待复核", ctx)

        if sid == "assign":
            if not seen(ctx, "assign_claimed"):
                d = click_control(ctx, ["一键领取", "领取"], reason="派遣领取",
                                  exclude=["已领取"], store=self.store)
                return d or wait_decision(0.4, "未确认派遣领取结果，等待复核", ctx)
            if not seen(ctx, "assign_dispatched"):
                d = click_control(ctx, ["一键派遣", "再次派遣", "派遣"], reason="重新派遣",
                                  exclude=["已派遣", "派遣中", "派遣委托"], store=self.store)
                return d or wait_decision(0.4, "未确认重新派遣结果，等待复核", ctx)
            return Decision(action=Action.press("esc", reason="派遣处理完毕，返回"), screen_id=sid,
                            confidence=ctx.confidence, reason="派遣领取与重派结果已确认，返回", source="task",
                            task_id=ctx.task_id)

        if sid == "daily_training":
            pts = read_number(ctx, ["活跃度", "/500"], default=None)
            if pts is not None:
                ctx.progress["daily_points"] = pts
            sub = ctx.subgoal.name if ctx.subgoal else ""
            if sub == "完成实训条目":
                pts = int(ctx.progress.get("daily_points", 0) or 0)
                if pts >= self.target_points or seen(ctx, "training_done"):
                    mark(ctx, "training_done", True)
                    return wait_decision(0.3, "实训活跃度已确认达标", ctx)
                d = click_control(ctx, KW_GOTO, exclude=["已完成"], reason="前往完成实训条目",
                                  store=self.store)
                return d or wait_decision(0.4, "未确认实训完成，等待复核", ctx)
            if "领取" in sub:
                if seen(ctx, "daily_reward_claimed"):
                    return Decision(action=Action.press("esc", reason="奖励已领取，返回"), screen_id=sid,
                                    confidence=ctx.confidence, reason="实训奖励领取结果已确认，返回",
                                    source="task", task_id=ctx.task_id)
                d = click_control(ctx, KW_CLAIM, exclude=["已领取"], reason="领取实训奖励",
                                  store=self.store)
                return d or wait_decision(0.4, "未确认实训奖励领取结果，等待复核", ctx)
            return None

        if sid in ("loading", "cutscene"):
            return wait_decision(0.5, "等待加载/过场", ctx)
        return None

    def on_finish(self, ctx: TaskContext, status: TaskStatus) -> None:
        self.progress.metrics["progress_snapshot"] = dict(ctx.progress)
