"""想一想（3/3）：决策规划器。

决策优先级（从高到低，每条都可被经验/配置调整）：
1. **叠加层优先**：弹窗/断线遮挡时先处理它，否则后面所有点击都是无效的；
2. **未知界面脱困**：真实输入后端由 Engine 在调用本规划器前拦截；纯合成后端才走恢复阶梯；
3. **任务领域处理器**：任务对当前界面有专门逻辑（对话推进、视觉伺服导航）时优先采用；
4. **界面图寻路**：从当前界面到子目标界面的最短路径，取第一跳的边执行；
5. **策略兜底**：以上都不可行时，用 Q 值在"当前界面的可用出边"里选最优，ε-贪心探索。
"""

from __future__ import annotations

import random
import re
import time
from dataclasses import dataclass, field
from typing import Any, Sequence

from astralpilot.cognition.navigator import Navigator
from astralpilot.cognition.screens import UNKNOWN, ActionSpec, ScreenGraph
from astralpilot.core.exceptions import NavigationError
from astralpilot.core.logger import get_logger
from astralpilot.core.types import Action, ActionKind, Decision, Perception, Rect, ScreenEstimate
from astralpilot.memory.experience import ExperienceStore
from astralpilot.perception.assets import AssetStore
from astralpilot.tasks.base import SubGoal, TaskContext, action_key

log = get_logger("planner")


@dataclass
class PolicyConfig:
    epsilon: float = 0.08
    learning_rate: float = 0.15
    discount: float = 0.95
    #: 未访问过的动作的乐观初值（鼓励探索）
    optimistic_init: float = 0.0
    #: 是否允许策略覆盖界面图的确定性路径（默认否：路径优先，策略只在无路径时生效）
    override_navigation: bool = False


@dataclass
class RecoveryStep:
    name: str
    action: Action
    #: 该步骤只应在这些界面（或 unknown）下尝试
    screens: tuple[str, ...] = ()


#: 脱困阶梯：从最温和到最激烈。顺序会被 Q 学习动态调整。
DEFAULT_RECOVERY: list[RecoveryStep] = [
    RecoveryStep("close_popup", Action(ActionKind.CLICK, x=1795, y=135, reason="脱困:点右上角关闭"),
                 screens=(UNKNOWN,)),
    RecoveryStep("click_center", Action(ActionKind.CLICK, x=960, y=600, reason="脱困:点击画面中央"),
                 screens=(UNKNOWN,)),
    RecoveryStep("press_esc", Action.press("esc", reason="脱困:ESC 关闭当前层"), screens=(UNKNOWN,)),
    RecoveryStep("press_enter", Action.press("enter", reason="脱困:回车确认"), screens=(UNKNOWN,)),
    RecoveryStep("press_space", Action.press("space", reason="脱困:空格跳过"), screens=(UNKNOWN,)),
    RecoveryStep("wait", Action.wait_for(1.2, reason="脱困:等待画面自行变化"), screens=(UNKNOWN,)),
    RecoveryStep("press_f", Action.press("f", reason="脱困:交互键"), screens=(UNKNOWN,)),
    RecoveryStep("wait_long", Action.wait_for(3.0, reason="脱困:长等待（可能是加载）"), screens=(UNKNOWN,)),
]


@dataclass
class PlannerStats:
    decisions: int = 0
    by_source: dict[str, int] = field(default_factory=dict)
    recovery_attempts: int = 0
    navigation_failures: int = 0
    no_action: int = 0
    overlay_handled: int = 0
    total_ms: float = 0.0
    explored: int = 0

    def bump(self, source: str) -> None:
        self.by_source[source] = self.by_source.get(source, 0) + 1


class Policy:
    """界面图上的 Q-learning 策略（表格型，状态=界面，动作=出边/脱困步骤）。"""

    def __init__(self, store: ExperienceStore, cfg: PolicyConfig | None = None) -> None:
        self.store = store
        self.cfg = cfg or PolicyConfig()
        self._cache: dict[str, dict[str, float]] = {}
        self._cache_ts = 0.0
        self.updates = 0

    def _table(self, screen_id: str) -> dict[str, float]:
        now = time.time()
        if now - self._cache_ts > 5.0 or not self._cache:
            self._cache = self.store.q_table()
            self._cache_ts = now
        return self._cache.get(screen_id, {})

    def q(self, screen_id: str, act: str) -> float:
        return self._table(screen_id).get(act, self.cfg.optimistic_init)

    def choose(self, screen_id: str, candidates: Sequence[str], rng: random.Random | None = None) -> tuple[str, bool]:
        """ε-贪心。返回 (动作, 是否探索)。"""
        if not candidates:
            return ("", False)
        r = rng or random
        if r.random() < self.cfg.epsilon:
            self.explored = True
            return (r.choice(list(candidates)), True)
        best = max(candidates, key=lambda c: self.q(screen_id, c))
        return (best, False)

    def learn(self, screen_id: str, act: str, reward: float, next_screen_id: str) -> float:
        q = self.store.update_q(screen_id, act, reward, next_screen_id,
                                lr=self.cfg.learning_rate, gamma=self.cfg.discount)
        self._cache.setdefault(screen_id, {})[act] = q
        self.updates += 1
        return q

    def rank(self, screen_id: str, candidates: Sequence[str]) -> list[tuple[str, float]]:
        return sorted(((c, self.q(screen_id, c)) for c in candidates), key=lambda kv: -kv[1])

    def invalidate(self) -> None:
        self._cache_ts = 0.0


class Planner:
    def __init__(
        self,
        graph: ScreenGraph,
        store: AssetStore,
        policy: Policy | None = None,
        navigator: Navigator | None = None,
        experience: ExperienceStore | None = None,
        recovery: Sequence[RecoveryStep] | None = None,
        max_recovery_attempts: int = 6,
        rng_seed: int | None = None,
    ) -> None:
        self.graph = graph
        self.store = store
        self.policy = policy or Policy(experience or ExperienceStore(), PolicyConfig())
        self.navigator = navigator or Navigator()
        self.recovery = list(recovery or DEFAULT_RECOVERY)
        self.max_recovery_attempts = max_recovery_attempts
        self.stats = PlannerStats()
        self._rng = random.Random(rng_seed)
        self._recovery_index = 0
        self._unknown_streak = 0
        self._last_screen = ""

    # ------------------------------------------------------------------ #
    def decide(self, perc: Perception, est: ScreenEstimate, ctx: TaskContext,
               subgoal: SubGoal | None = None) -> Decision:
        t0 = time.perf_counter()
        self.stats.decisions += 1
        d = self._decide(perc, est, ctx, subgoal)
        self.stats.total_ms += (time.perf_counter() - t0) * 1000
        self.stats.bump(d.source)
        return d

    def _decide(self, perc: Perception, est: ScreenEstimate, ctx: TaskContext,
                subgoal: SubGoal | None) -> Decision:
        # --- 1. 叠加层优先 --- #
        overlay = self._detect_overlay(perc, est)
        if overlay is not None:
            self.stats.overlay_handled += 1
            return overlay

        # --- 2. 未知界面脱困 --- #
        if est.is_unknown:
            self._unknown_streak += 1
            return self._recover(perc, est, ctx)
        self._unknown_streak = 0
        if est.screen_id != self._last_screen:
            self._recovery_index = 0
            self._last_screen = est.screen_id

        # --- 3. 任务领域处理器 --- #
        task = getattr(ctx, "task", None)
        if task is not None:
            try:
                d = task.handle_screen(ctx)
            except Exception as e:  # noqa: BLE001
                log.exception("任务处理器异常: %s", e)
                d = None
            if d is not None and d.action.kind is not ActionKind.NOOP:
                d.source = d.source or "task"
                return d

        # --- 4. 界面图寻路 --- #
        target = subgoal.screen_id if subgoal else None
        if target and target != est.screen_id:
            d = self._navigate(perc, est, ctx, target)
            if d is not None:
                return d

        # --- 5. 当前界面上的可用出边（含 Q 策略排序）--- #
        d = self._use_edges(perc, est, ctx, subgoal)
        if d is not None:
            return d

        # --- 6. 实在没事干：等待 --- #
        self.stats.no_action += 1
        return Decision(action=Action.wait_for(0.5, reason="无可用动作，等待画面变化"),
                        screen_id=est.screen_id, confidence=est.confidence,
                        reason="无可用动作", source="fallback",
                        task_id=ctx.task_id)

    # ------------------------------------------------------------------ #
    def _detect_overlay(self, perc: Perception, est: ScreenEstimate) -> Decision | None:
        """检测叠加层（弹窗/断线）并给出关闭动作。

        硬线护栏：若叠加层是**二次确认框**（同时有「确认」与「取消」），
        关闭动作只能落在「取消」上，绝不能落到「确认」——
        那是不可逆操作（实测真实帧 m2_01_confirm.png：盲关会点右上角，
        而 find_control 定位到的是「确认」= 确认删除）。
        """
        overlays = est.sources.get("overlays") or []
        for sid, score in overlays:
            node = self.graph.get(sid)
            if node is None or not node.dismiss:
                continue  # 不是"遮挡"而是"交互机会"（interact_prompt）：交给任务处理器
            # 优先用登记的关闭边
            for e in node.edges:
                if "close" in e.name or "关闭" in e.name or e.tags and "close" in e.tags:
                    pt = self._resolve_target(perc, e)
                    if pt:
                        pt = self._guard_confirm_click(perc, pt, sid)
                        if pt is None:
                            continue
                        return Decision(action=Action.click(*pt, reason=f"关闭叠加层 {sid}:{e.name}"),
                                        screen_id=sid, confidence=float(score),
                                        reason=f"叠加层 {sid} 需要关闭", source="overlay",
                                        task_id="")
            # 退化：点锚点里 kind=button 且名字含 close 的模板
            for tid in node.anchor_ids():
                if "close" in tid or "btn_x" in tid:
                    hit = perc.find(tid)
                    if hit:
                        return Decision(action=Action.click_rect(hit.rect, reason=f"关闭叠加层 {sid}"),
                                        screen_id=sid, confidence=float(score),
                                        reason=f"叠加层 {sid} 关闭按钮", source="overlay")
            # 再退化：右上角常见关闭位置
            return Decision(action=Action(ActionKind.CLICK, x=1795, y=135, reason=f"盲关叠加层 {sid}"),
                            screen_id=sid, confidence=float(score) * 0.6,
                            reason=f"叠加层 {sid} 未找到关闭按钮，尝试右上角", source="overlay")
        return None

    # ------------------------------------------------------------------ #
    @staticmethod
    def _guard_confirm_click(perc: Perception, pt: tuple[int, int], sid: str) -> tuple[int, int] | None:
        """叠加层关闭动作的硬线护栏：确认框里不许点「确认」。

        判据：当前帧同时有「确认」与「取消」两个按钮（= 二次确认框），
        且落点命中「确认/确定」按钮 -> 拒绝该落点（返回 None）。
        只有确认键的普通结算弹窗不受影响。
        """
        from astralpilot.tasks.common import (  # 局部导入避免循环依赖
            CANCEL_BUTTON_WORDS,
            CONFIRM_BUTTON_WORDS,
        )

        confirm = [h for h in perc.texts
                   if re.sub(r"\s+", "", h.text) in CONFIRM_BUTTON_WORDS]
        cancel = [h for h in perc.texts
                  if re.sub(r"\s+", "", h.text) in CANCEL_BUTTON_WORDS]
        if not confirm or not cancel:
            return pt
        x, y = pt
        for hit in confirm:
            if hit.rect.contains(x, y):
                log.warning("二次确认框护栏：拒绝关闭叠加层 %s 时点「%s」", sid, hit.text)
                return None
        return pt

    # ------------------------------------------------------------------ #
    def _recover(self, perc: Perception, est: ScreenEstimate, ctx: TaskContext) -> Decision:
        """未知界面：走脱困阶梯，用 Q 值决定先试哪个。"""
        self.stats.recovery_attempts += 1
        if self._unknown_streak > self.max_recovery_attempts * 3:
            return Decision(action=Action.wait_for(2.0, reason="长时间未知界面，等待并请求人工"),
                            screen_id=UNKNOWN, confidence=0.0,
                            reason=f"连续 {self._unknown_streak} 步未知界面，建议人工接管",
                            source="human", task_id=ctx.task_id)

        candidates = [s.name for s in self.recovery]
        # Q 值排序 + ε-贪心：让机器人自己学会"哪种脱困动作有效"
        chosen, explored = self.policy.choose(UNKNOWN, candidates, self._rng)
        if explored:
            self.stats.explored += 1
        step = next((s for s in self.recovery if s.name == chosen), self.recovery[0])
        self._recovery_index += 1
        return Decision(action=step.action, screen_id=UNKNOWN, confidence=0.0,
                        reason=f"未知界面脱困(第{self._recovery_index}次, Q={self.policy.q(UNKNOWN, chosen):.3f})",
                        source="policy" if chosen else "recovery", task_id=ctx.task_id,
                        alternatives=[f"{n}:{self.policy.q(UNKNOWN, n):.2f}" for n, _ in
                                      self.policy.rank(UNKNOWN, candidates)[:4]])

    # ------------------------------------------------------------------ #
    def _navigate(self, perc: Perception, est: ScreenEstimate, ctx: TaskContext, target: str) -> Decision | None:
        try:
            hops = self.graph.actions_along(est.screen_id, target)
        except NavigationError as e:
            self.stats.navigation_failures += 1
            log.debug("寻路失败 %s->%s: %s", est.screen_id, target, e)
            return None
        if not hops:
            return None
        edge, src, dst = hops[0]
        # 被动转移没有可点击的控件：只能反复执行"推进"动作，直到识别层观测到界面变化
        if edge.passive:
            adv = self.graph.advance_edge(src)
            if adv is not None:
                pt = self._resolve_target(perc, adv)
                act = adv.to_action(*(pt or (0, 0)), reason=f"推进 {src}->{dst}")
                if adv.kind == "key":
                    act = Action.press(adv.key, reason=f"推进 {src}->{dst}")
                elif adv.kind == "wait":
                    act = Action.wait_for(adv.wait, reason=f"等待 {src}->{dst}")
            else:
                act = Action.wait_for(0.6, reason=f"等待被动转移 {src}->{dst}")
            return Decision(action=act, screen_id=est.screen_id, confidence=est.confidence,
                            reason=f"被动转移 {src}->{dst}（目标 {target}），执行推进动作",
                            source="passive", task_id=ctx.task_id)
        pt = self._resolve_target(perc, edge)
        if pt is None:
            self.stats.navigation_failures += 1
            log.debug("边 %s.%s 的目标控件没找到", src, edge.name)
            return None
        act = edge.to_action(pt[0], pt[1], reason=f"导航 {src}->{dst} ({edge.name})")
        path_ids = [src, dst]
        try:
            path_ids = self.graph.path(est.screen_id, target)[:4]
        except NavigationError:
            pass
        return Decision(action=act, screen_id=est.screen_id, confidence=est.confidence,
                        reason=f"界面图寻路 -> {target}，路径 {'>'.join(path_ids)}",
                        source="graph", task_id=ctx.task_id,
                        alternatives=[f"{e.name}->{e.target}" for e in (self.graph.get(src).edges if self.graph.get(src) else [])])

    def _resolve_target(self, perc: Perception, edge: ActionSpec) -> tuple[int, int] | None:
        """把一条边解析成可点击的逻辑坐标。模板 > 文字 > 比例框 > 固定点。"""
        if edge.kind == "key" or edge.kind == "wait":
            return (0, 0)
        if edge.template_id:
            for h in perc.find_all(edge.template_id, edge.min_confidence):
                return h.rect.center
            # 模板没命中：用素材登记的文字做 OCR 兜底
            try:
                asset = self.store.get(edge.template_id)
            except Exception:  # noqa: BLE001
                asset = None
            if asset is not None and asset.text:
                hit = perc.text_contains(asset.text)
                if hit:
                    return hit.rect.center
        for kw in edge.requires_text:
            hit = perc.text_contains(kw)
            if hit:
                return hit.rect.center
        if edge.ratio:
            r = Rect.from_ratio(*edge.ratio)
            return r.center
        if edge.point:
            return int(edge.point[0]), int(edge.point[1])
        if edge.kind == "click_point":
            return None
        return None

    # ------------------------------------------------------------------ #
    def _use_edges(self, perc: Perception, est: ScreenEstimate, ctx: TaskContext,
                   subgoal: SubGoal | None) -> Decision | None:
        node = self.graph.get(est.screen_id)
        if node is None or not node.edges:
            return None
        # 可用边：前置条件满足 + 目标可解析
        usable: list[tuple[ActionSpec, tuple[int, int]]] = []
        for e in node.edges:
            if e.passive:
                continue  # 被动边不能作为主动选择，否则会在原地"假装"跳转
            if e.requires and not all(perc.find(t) is not None for t in e.requires):
                continue
            if e.requires_text and not all(perc.text_contains(t) is not None for t in e.requires_text):
                continue
            pt = self._resolve_target(perc, e)
            if pt is None and e.kind not in ("key", "wait"):
                continue
            usable.append((e, pt or (0, 0)))
        if not usable:
            return None

        # 优先选择"朝子目标靠近"的边
        if subgoal and subgoal.screen_id:
            for e, pt in usable:
                if e.target == subgoal.screen_id:
                    return self._mk(e, pt, est, ctx, "edge_to_goal",
                                    f"直接前往子目标界面 {subgoal.screen_id}")
            ranked = []
            for e, pt in usable:
                d = self.graph.distance(e.target, subgoal.screen_id)
                ranked.append((d, e, pt))
            ranked.sort(key=lambda z: z[0])
            if ranked and ranked[0][0] < float("inf"):
                _, e, pt = ranked[0]
                return self._mk(e, pt, est, ctx, "edge_toward_goal",
                                f"朝 {subgoal.screen_id} 前进一跳 -> {e.target}（剩余代价 {ranked[0][0]:.2f}）")

        # 否则用 Q 策略在可用边里选（这就是"自我判断"：同样界面下多次尝试后偏好高回报动作）
        names = [e.name for e, _ in usable]
        chosen, explored = self.policy.choose(est.screen_id, [action_key(est.screen_id, n) for n in names], self._rng)
        if explored:
            self.stats.explored += 1
        cname = chosen.split("::", 1)[1] if "::" in chosen else (names[0] if names else "")
        for e, pt in usable:
            if e.name == cname:
                return self._mk(e, pt, est, ctx, "policy",
                                f"策略选择 {e.name}（Q={self.policy.q(est.screen_id, chosen):.3f}）")
        e, pt = usable[0]
        return self._mk(e, pt, est, ctx, "edge", f"采用首个可用边 {e.name}")

    def _mk(self, edge: ActionSpec, pt: tuple[int, int], est: ScreenEstimate, ctx: TaskContext,
            source: str, reason: str) -> Decision:
        act = edge.to_action(pt[0], pt[1], reason=edge.name)
        if edge.kind == "key":
            act = Action.press(edge.key, reason=edge.name)
        elif edge.kind == "wait":
            act = Action.wait_for(edge.wait, reason=edge.name)
        return Decision(action=act, screen_id=est.screen_id, confidence=est.confidence,
                        reason=reason, source=source, task_id=ctx.task_id,
                        alternatives=[f"{e.name}->{e.target}" for e in
                                      (self.graph.get(est.screen_id).edges if self.graph.get(est.screen_id) else [])])

    # ------------------------------------------------------------------ #
    def learn(self, screen_id: str, act_key: str, reward: float, next_screen_id: str) -> float:
        return self.policy.learn(screen_id, act_key, reward, next_screen_id)

    def report(self) -> dict[str, Any]:
        n = max(1, self.stats.decisions)
        return {
            "decisions": self.stats.decisions,
            "avg_ms": round(self.stats.total_ms / n, 2),
            "by_source": dict(self.stats.by_source),
            "overlay_handled": self.stats.overlay_handled,
            "recovery_attempts": self.stats.recovery_attempts,
            "navigation_failures": self.stats.navigation_failures,
            "no_action": self.stats.no_action,
            "explored": self.stats.explored,
            "policy_updates": self.policy.updates,
            "unknown_streak": self._unknown_streak,
            "navigator": self.navigator.report(),
        }
