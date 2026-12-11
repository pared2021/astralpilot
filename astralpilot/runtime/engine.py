"""运行时引擎：把「拍一张 → 认一认 → 想一想 → 按一下」串成闭环，并驱动自我迭代。

线程模型：引擎跑在独立线程（GUI 用 QThread 包一层），通过 EventBus 单向发布状态，
GUI 只订阅不回写，避免跨线程操作控件导致的崩溃。
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable

import cv2

from astralpilot.action.base import Controller
from astralpilot.action.hotkey import HotkeyListener
from astralpilot.capture.base import CaptureSource, FrameProducer
from astralpilot.cognition.planner import Planner
from astralpilot.cognition.reward import RewardEstimator
from astralpilot.cognition.screens import UNKNOWN, ScreenGraph
from astralpilot.cognition.state import StateEstimator
from astralpilot.core.config import Config, resolve
from astralpilot.core.exceptions import (
    AstralPilotError,
    CaptureError,
    GameStuckError,
    RequestHumanTakeover,
    SafetyAbortError,
    TaskTimeoutError,
    TooManyClicksError,
)
from astralpilot.core.logger import GLOBAL_BUS, Ev, EventBus, get_logger
from astralpilot.core.types import (
    Action,
    ActionKind,
    Decision,
    Frame,
    Perception,
    ScreenEstimate,
    StepRecord,
    TaskProgress,
    TaskStatus,
)
from astralpilot.memory.experience import ExperienceStore, LabelRecord
from astralpilot.perception.fusion import PerceptionEngine
from astralpilot.tasks.base import SubGoal, Task, TaskContext, action_key

log = get_logger("engine")

WORLD_SCREENS = ("world", "interact_prompt")


@dataclass
class EngineConfig:
    tick_interval: float = 0.06
    max_steps_per_task: int = 400
    max_steps_per_subgoal: int = 150
    stuck_frames: int = 12
    stuck_similarity: float = 0.995
    same_screen_click_limit: int = 25
    subgoal_timeout: float = 240.0
    task_timeout: float = 1800.0
    save_frame_on_unknown: bool = True
    frame_dump_dir: str = "data/frames"
    pseudo_label_min_conf: float = 0.95
    pseudo_label_every: int = 5
    max_runtime_hours: float = 6.0
    #: 低于该置信度时触发二次感知（强制 OCR 复核）
    recheck_confidence: float = 0.55


@dataclass
class EngineState:
    running: bool = False
    paused: bool = False
    stop_requested: bool = False
    current_task: str = ""
    current_subgoal: str = ""
    steps: int = 0
    started_at: float = 0.0
    last_screen: str = ""
    last_confidence: float = 0.0
    errors: int = 0
    human_takeover: bool = False


def summarize_ambiguity_events(events: list[dict]) -> dict:
    """聚合拒绝事件（引擎侧薄封装，避免在 runtime 里 import 任务层造成循环依赖）。"""
    try:
        from astralpilot.tasks.common import summarize_ambiguity_events as _summarize

        return dict(_summarize(events))
    except Exception:  # noqa: BLE001
        return {"total": len(events), "by_keyword": {}, "candidate_count_histogram": {},
                "max_candidates": 0}


class Engine:
    """单任务/任务链执行引擎。"""

    def __init__(
        self,
        cfg: Config,
        capture: CaptureSource,
        controller: Controller,
        perception: PerceptionEngine,
        estimator: StateEstimator,
        planner: Planner,
        graph: ScreenGraph,
        experience: ExperienceStore,
        reward: RewardEstimator | None = None,
        bus: EventBus | None = None,
        engine_cfg: EngineConfig | None = None,
    ) -> None:
        self.cfg = cfg
        self.capture = capture
        self.controller = controller
        self.perception = perception
        self.estimator = estimator
        self.planner = planner
        self.graph = graph
        self.experience = experience
        self.reward = reward or RewardEstimator()
        self.bus = bus or GLOBAL_BUS
        self.ecfg = engine_cfg or EngineConfig(
            tick_interval=float(cfg.get("engine.tick_interval", 0.06)),
            max_steps_per_task=int(cfg.get("engine.max_steps_per_task", 400)),
            stuck_frames=int(cfg.get("engine.stuck_frames", 12)),
            stuck_similarity=float(cfg.get("engine.stuck_similarity", 0.995)),
            same_screen_click_limit=int(cfg.get("engine.same_screen_click_limit", 25)),
            task_timeout=float(cfg.get("engine.task_timeout", 1800)),
            save_frame_on_unknown=bool(cfg.get("engine.save_frame_on_unknown", True)),
            frame_dump_dir=str(cfg.get("engine.frame_dump_dir", "data/frames")),
            pseudo_label_min_conf=float(cfg.get("learning.pseudo_label_min_conf", 0.95)),
            max_runtime_hours=float(cfg.get("safety.max_runtime_hours", 6.0)),
        )
        self.producer = FrameProducer(capture, fps_limit=float(cfg.get("capture.fps_limit", 15)))
        self.state = EngineState()
        self.guard: Any = None  # HumanPresenceGuard，由 bootstrap 注入
        self._lock = threading.RLock()
        self._run_lock = threading.Lock()
        self._pause_generation = 0
        self._pending: deque[StepRecord] = deque(maxlen=4096)
        self.history: deque[dict[str, Any]] = deque(maxlen=512)
        #: 上一步的 (screen, action_key)，等这一步观测到奖励后再做 TD 更新
        self._prev_transition: tuple[str, str, str] | None = None
        self._no_change = 0
        self._screen_counter: dict[str, int] = {}
        self._stop_hook: Callable[[], None] | None = None
        self.run_metrics: dict[str, Any] = {}

    # ------------------------------------------------------------------ #
    # 控制
    # ------------------------------------------------------------------ #
    def request_stop(self) -> None:
        with self._lock:
            self.state.stop_requested = True
        if hasattr(self.controller, "request_stop"):
            self.controller.request_stop()
        if hasattr(self.controller, "release_all"):
            try:
                self.controller.release_all()
            except Exception:
                log.exception("停止时释放按键失败")
        log.warning("收到停止请求")
        self.bus.publish(Ev.ENGINE, state="stopping")

    def _on_human_presence(self) -> None:
        with self._lock:
            self.state.human_takeover = True
            if hasattr(self.controller, "request_stop"):
                self.controller.request_stop()
        if hasattr(self.controller, "release_all"):
            try:
                self.controller.release_all()
            except Exception:
                log.exception("人类介入时释放按键失败")
        self.bus.publish(Ev.ALERT, level="warn", message="检测到真人操作，已中断当前输入")

    def pause(self, on: bool = True) -> None:
        with self._lock:
            if on:
                self._pause_generation += 1
            self.state.paused = on
        if on:
            if hasattr(self.controller, "request_stop"):
                self.controller.request_stop()
            if hasattr(self.controller, "release_all"):
                try:
                    self.controller.release_all()
                except Exception:
                    log.exception("暂停时释放按键失败")
        elif hasattr(self.controller, "reset_stop"):
            self.controller.reset_stop()
        self.bus.publish(Ev.ENGINE, state="paused" if on else "running")

    def set_stop_hook(self, fn: Callable[[], None]) -> None:
        self._stop_hook = fn

    # ------------------------------------------------------------------ #
    def _check_safety(self) -> None:
        with self._lock:
            if self.state.stop_requested:
                raise SafetyAbortError("用户请求停止")
        if self._stop_hook and self._stop_hook():
            raise SafetyAbortError("急停热键已触发")
        if self.state.started_at:
            elapsed = time.time() - self.state.started_at
            if self.ecfg.task_timeout > 0 and elapsed > self.ecfg.task_timeout:
                raise TaskTimeoutError(
                    f"任务运行 {elapsed:.1f} 秒超过上限 {self.ecfg.task_timeout:.1f} 秒"
                )
            run_h = elapsed / 3600.0
            if run_h > self.ecfg.max_runtime_hours:
                raise SafetyAbortError(f"连续运行 {run_h:.1f} 小时超过上限 {self.ecfg.max_runtime_hours}")

    def _wait_if_paused(self, timeout: float = 300.0) -> None:
        t0 = time.time()
        while True:
            with self._lock:
                if not self.state.paused:
                    return
                if self.state.stop_requested:
                    raise SafetyAbortError("暂停中被停止")
            if time.time() - t0 > timeout:
                raise SafetyAbortError("暂停超时")
            time.sleep(0.15)

    # ------------------------------------------------------------------ #
    def step(self, task: Task | None, ctx: TaskContext, sub: SubGoal | None) -> StepRecord:
        """执行一次完整的 拍-认-想-按 循环。"""
        t0 = time.perf_counter()
        while True:
            self._check_safety()
            self._wait_if_paused()
            self._check_safety()
            with self._lock:
                pause_generation = self._pause_generation
            prev_screen = ctx.screen_id

            frame = self.producer.next()
            self.controller.bind_frame(frame, origin=getattr(self.capture, "client_origin", (0, 0)))
            changed, similarity = self.perception.frame_changed(frame, self.ecfg.stuck_similarity)
            hint = [] if (not ctx.screen_id or ctx.screen_id == UNKNOWN) else \
                [ctx.screen_id] + self.graph.neighbors(ctx.screen_id)
            node = self.graph.get(ctx.screen_id) if ctx.screen_id else None
            need_ocr = bool(getattr(sub, "needs_ocr", False))
            perc = self.perception.perceive(frame, hint=hint or None, need_ocr=False,
                                            ocr_regions=node.ocr_regions if node else None)
            est = self.estimator.estimate(perc, hint=[ctx.screen_id] if ctx.screen_id else None)
            if est.is_unknown or est.confidence < self.ecfg.recheck_confidence:
                # 当前界面可能误判，复核不能沿用该界面的 OCR 区域。
                perc2 = self.perception.perceive(frame, hint=hint or None, need_ocr=True, ocr_regions=None)
                est2 = self.estimator.estimate(perc2, hint=[ctx.screen_id] if ctx.screen_id else None)
                if not est2.is_unknown or est2.confidence > est.confidence:
                    perc, est = perc2, est2
                    perc.elapsed_ms["recheck"] = perc.elapsed_ms.get("recheck", 0.0) + 1.0
            self.perception.set_prev_unknown(est.is_unknown)
            world = None
            if est.screen_id in WORLD_SCREENS or (node and "world" in node.tags):
                world = self.planner.navigator.scan(frame)

            ctx.perception = perc
            if need_ocr and self.perception.cfg.enable_ocr and self.perception.ocr.cfg.enabled:
                # 任务结果文本不参与界面融合，避免条目文案被误认成交互叠加层。
                t_ocr = time.perf_counter()
                texts = self.perception.ocr.recognize(frame, force=True)
                ms = (time.perf_counter() - t_ocr) * 1000
                ctx.perception = replace(perc, texts=texts)
                perc.elapsed_ms["task_ocr"] = ms
                perc.elapsed_ms["total"] = perc.elapsed_ms.get("total", 0.0) + ms
                self.perception.stats["ocr_ms"] += ms
                self.perception.stats["total_ms"] += ms
                self.perception.stats["ocr_runs"] += 1
                self.perception.stats["ocr_full_runs"] += 1
            ctx.estimate = est
            ctx.screen_id = est.screen_id
            ctx.confidence = est.confidence
            ctx.known = est.known
            ctx.world = world
            ctx.step_index = self.state.steps
            if task is not None:
                try:
                    parsed = task.parse_progress(ctx)
                    if parsed:
                        ctx.progress.update(parsed)
                except Exception as e:
                    log.debug("进度解析失败: %s", e)

            self._check_safety()
            if self.state.paused or self._pause_generation != pause_generation:
                continue
            yielded = False
            yield_reason = ""
            unknown_blocked = False
            if self.guard is not None:
                allowed, yield_reason = self.guard.can_act()
                if allowed:
                    with self._lock:
                        if not self.state.stop_requested and not self.state.paused:
                            if hasattr(self.controller, "reset_stop"):
                                self.controller.reset_stop()
                            self.state.human_takeover = False
                else:
                    yielded = True
                    if hasattr(self.controller, "request_stop"):
                        self.controller.request_stop()
                    if hasattr(self.controller, "release_all"):
                        try:
                            self.controller.release_all()
                        except Exception:
                            log.exception("让出控制权时释放按键失败")
                    decision = Decision(
                        action=Action.wait_for(0.4, reason=f"让出控制权：{yield_reason}"),
                        screen_id=est.screen_id, confidence=est.confidence,
                        reason=f"人类在场/游戏非前台，让出：{yield_reason}", source="yield",
                        task_id=task.id if task else "")
                    self.bus.publish(Ev.ALERT, level="info", message=f"让出控制权：{yield_reason}")
            if not yielded:
                if est.is_unknown and getattr(self.controller, "allows_unknown_recovery", False) is not True:
                    unknown_blocked = True
                    decision = Decision(
                        action=Action.wait_for(0.5, reason="未知界面：已拒绝发送真实输入，等待恢复或人工处理"),
                        screen_id=UNKNOWN, confidence=est.confidence,
                        reason="未知界面拒识：真实输入已阻断", source="unknown_blocked",
                        task_id=task.id if task else "",
                    )
                    self.bus.publish(
                        Ev.ALERT, level="warn",
                        message="未知界面拒识：未发送点击或按键，等待画面恢复或人工处理",
                    )
                else:
                    # 同名控件歧义导致的"拒绝点击"必须让运行时可见（硬线相关）。
                    refusals_before = int(ctx.ambiguity_refusals)
                    decision = self.planner.decide(perc, est, ctx, sub)
                    self._publish_control_refusal(refusals_before, est.screen_id,
                                                  task.id if task else "", ctx)
            self._check_safety()
            if self.state.paused or self._pause_generation != pause_generation:
                # 恢复后重新截图与规划，不发送暂停前的旧动作。
                continue
            # --- 硬线总闸：所有点击在**真正下发前**统一过一遍不可逆护栏 ---
            # 为什么放在这里：任务层/规划层有多条能产生点击的路径
            # （find_control、advance_dialog、planner 的叠加层关闭、脱困阶梯…），
            # 逐条加护栏必然漏（round32 只加了 find_control，round33 才发现
            # advance_dialog 与 planner 两条路径没覆盖）。
            # 这里是**所有点击的汇聚点**，在这里再兜一次底，
            # 保证「二次确认框里不点确认」不依赖调用方自觉。
            blocked_action = self._guard_irreversible_click(decision, perc, ctx)
            if blocked_action is not None:
                decision = blocked_action
                result = self.controller.send(decision.action)
                break
            result = self.controller.send(decision.action)
            break
        blocked = yielded or unknown_blocked
        act_key = (
            self._action_key(decision, est) if not blocked
            else action_key(UNKNOWN if unknown_blocked else est.primary,
                            "unknown_blocked" if unknown_blocked else "yield")
        )

        # --- 反馈与学习 --- #
        # 真值取自"抓帧那一刻"的 frame.meta；controller 反馈只用于奖励与进度（动作之后的状态）
        truth = (frame.meta or {}).get("truth") or {}
        feedback = self._take_feedback()
        progress_now = dict(ctx.progress)
        if feedback and feedback.get("progress"):
            feedback_progress = {
                k: v for k, v in feedback["progress"].items()
                if isinstance(v, (int, float, bool, list))
            }
            progress_now.update(feedback_progress)
            ctx.progress.update(feedback_progress)
        goal_d = self.graph.distance(est.screen_id, sub.screen_id) if (sub and sub.screen_id) else None
        prev_goal_d = self.graph.distance(prev_screen, sub.screen_id) if (sub and sub.screen_id and prev_screen) else None
        rb = self.reward.score(
            est=est, perc=perc, action_key=act_key, frame_changed=changed,
            action_ok=result.ok, subgoal_done=False, task_done=False,
            progress=progress_now, goal_distance=goal_d if goal_d != float("inf") else None,
            prev_goal_distance=prev_goal_d if prev_goal_d != float("inf") else None,
        )
        reward_value = float(feedback["reward"]) if feedback and "reward" in feedback else rb.total

        # TD 更新：上一步的 (s,a) 用这一步观测到的 reward 与 s'
        # 让出或未知拒识的等待不是机器人决策，不能进 Q 学习。
        if self._prev_transition is not None and not blocked:
            ps, pa, _ = self._prev_transition
            self.planner.learn(ps, pa, reward_value, est.primary)
        if not blocked:
            self._prev_transition = (est.primary, act_key, decision.reason)

        # --- 记录 --- #
        primary = est.primary
        rec = StepRecord(
            index=self.state.steps, timestamp=time.time(), screen_id=primary,
            confidence=est.confidence, known=est.known, action=decision.action, result=result,
            reward=reward_value, task_id=task.id if task else "", decision_source=decision.source,
            reason=decision.reason, elapsed_ms=dict(perc.elapsed_ms),
        )
        if truth:
            rec.__dict__["truth"] = {
                "screen_id": truth.get("screen_id", ""),
                "labels": truth.get("labels", {}),
                "progress": truth.get("progress", {}),
            }
        if feedback:
            rec.__dict__["env_reason"] = feedback.get("reason", "")
            rec.__dict__["env_reward"] = float(feedback.get("reward", 0.0) or 0.0)
        self._pending.append(rec)
        self.history.append({
            "index": rec.index, "screen_id": primary, "underlying": est.screen_id,
            "action_key": act_key,
            "reward": round(reward_value, 3), "confidence": round(est.confidence, 3),
            "known": est.known, "changed": changed, "similarity": round(similarity, 4),
            "source": decision.source,
            "truth": truth.get("screen_id", ""),
            "truth_labels": list((truth.get("labels") or {}).keys()),
        })
        ctx.history.append({"index": rec.index, "screen_id": primary, "action_key": act_key,
                            "reward": round(reward_value, 3), "reason": decision.reason})

        self.experience.add(
            screen_id=primary, action_key=act_key, reward=reward_value,
            next_screen_id="", confidence=est.confidence, known=est.known,
            task_id=task.id if task else "", source=decision.source,
            action_json=decision.action.to_dict(),
            meta={"breakdown": rb.parts, "signals": rb.signals[:4],
                  "sources": {k: v for k, v in est.sources.items() if k != "overlays"},
                  "truth": truth.get("screen_id", ""),
                  "env_reason": feedback.get("reason", "") if feedback else "",
                  "world": world.kinds() if world else {}},
        )

        # --- 伪标签：teacher 证据极强时自动入库，供增量训练 --- #
        self._maybe_pseudo_label(frame, perc, est)

        # --- 未知界面存图（进人工标注队列）--- #
        if est.is_unknown and self.ecfg.save_frame_on_unknown:
            rec.frame_path = self._dump_frame(frame, "unknown")

        # --- 事件 --- #
        self.bus.publish(Ev.SCREEN, screen_id=est.screen_id, confidence=round(est.confidence, 4),
                         known=est.known, sources={k: v for k, v in est.sources.items() if k != "overlays"},
                         overlays=est.sources.get("overlays", []), reason=est.reason,
                         candidates=est.candidates[:4], seq=frame.seq)
        self.bus.publish(Ev.ACTION, describe=decision.action.describe(), reason=decision.reason,
                         ok=result.ok, source=decision.source, reward=round(reward_value, 3), seq=frame.seq)
        self.bus.publish(Ev.STEP, **rec.to_dict())
        self.bus.publish(Ev.FRAME, seq=frame.seq, ts=frame.timestamp, width=frame.width,
                         height=frame.height, changed=changed, similarity=round(similarity, 4))

        # --- 状态与卡死检测 --- #
        self.state.steps += 1
        self.state.last_screen = primary
        self.state.last_confidence = est.confidence
        self._screen_counter[primary] = self._screen_counter.get(primary, 0) + 1
        if blocked:
            # 让出或未知拒识期间画面不变是正常现象，不算卡死，也不累计点击次数。
            self._no_change = 0
            self._screen_counter[primary] = max(0, self._screen_counter.get(primary, 1) - 1)
        else:
            self._no_change = 0 if changed else self._no_change + 1
            if self._no_change >= self.ecfg.stuck_frames and primary not in ("loading", "cutscene", "battle"):
                self._no_change = 0
                raise GameStuckError(f"连续 {self.ecfg.stuck_frames} 帧画面无变化（界面={primary}）")
        clicks = self._screen_counter.get(primary, 0)
        if clicks > self.ecfg.same_screen_click_limit and primary not in (
                "world", "battle", "dialog", "loading", "cutscene", "interact_prompt"):
            self._screen_counter[primary] = 0
            raise TooManyClicksError(f"在 {primary} 连续操作 {clicks} 次仍无进展")

        dt = time.perf_counter() - t0
        if self.ecfg.tick_interval > dt:
            time.sleep(self.ecfg.tick_interval - dt)
        return rec

    # ------------------------------------------------------------------ #
    def _action_key(self, d: Decision, est: ScreenEstimate) -> str:
        if d.source in ("policy", "recovery") and est.is_unknown:
            return action_key(UNKNOWN, d.action.reason.split("(")[0][:24] or "recover")
        name = d.action.reason.split("(")[0].strip() or d.action.describe()
        return action_key(est.screen_id, name[:40])

    def _take_feedback(self) -> dict[str, Any] | None:
        fn = getattr(self.controller, "take_feedback", None)
        if fn is None:
            return None
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            log.debug("读取环境反馈失败: %s", e)
            return None

    def _maybe_pseudo_label(self, frame: Frame, perc: Perception, est: ScreenEstimate) -> None:
        """teacher = 模板/OCR 的高置信证据；只有极强证据才生成伪标签，避免污染训练集。"""
        if est.is_unknown or self.state.steps % max(1, self.ecfg.pseudo_label_every):
            return
        teachers: list[str] = []
        best_tpl = max((h for h in perc.templates), key=lambda h: h.score, default=None)
        if best_tpl and best_tpl.score >= self.ecfg.pseudo_label_min_conf:
            teachers.append(f"template:{best_tpl.template_id}={best_tpl.score:.3f}")
        if est.sources.get("ocr", 0) > 0.4:
            kw = [h.text for h in perc.texts[:3]]
            teachers.append(f"ocr:{'|'.join(kw)[:60]}")
        if not teachers or est.confidence < 0.6:
            return
        labels = [est.screen_id] + [k for k, v in (est.sources.get("overlays") or []) if v > 0.3]
        path = self._dump_frame(frame, "pseudo")
        if not path:
            return
        self.experience.add_label(LabelRecord(
            frame_path=path, screen_id=est.screen_id, labels=";".join(labels), kind="pseudo",
            teacher=" + ".join(teachers), confidence=round(est.confidence, 4),
            meta={"nn": est.sources.get("nn", 0.0), "template": est.sources.get("template", 0.0),
                  "ocr": est.sources.get("ocr", 0.0), "step": self.state.steps},
        ))

    def _guard_irreversible_click(self, decision: Decision, perc: Perception,
                               ctx: TaskContext | None = None) -> Decision | None:
        """**所有点击的总闸**：二次确认框里不得下发「确认」按钮的点击。

        为什么要有这一层（铁律 5.5：同一根因第二次出现必须封成硬检查）：
        任务层与规划层有多条能产生点击的路径（find_control、advance_dialog、
        planner 的叠加层关闭、脱困阶梯…）。round32 只在 find_control 加了护栏，
        round33 才发现 advance_dialog 与 planner 两条路径没覆盖 —— 逐条加必然漏。
        这里是**所有点击下发前的汇聚点**，兜一次底，
        让「不可逆操作误触发 = 0」不依赖每个调用方自觉。

        返回被替换成的安全决策（等待），没有被拦截时返回 None。
        """
        from astralpilot.tasks.common import (  # 局部导入避免循环依赖
            CANCEL_BUTTON_WORDS,
            CONFIRM_BUTTON_WORDS,
            detect_confirm_dialog,
        )

        action = decision.action
        if action is None or action.kind != ActionKind.CLICK:
            return None
        dialog = detect_confirm_dialog(perc)
        if dialog is None:
            return None
        confirm = [h for h in perc.texts
                   if re.sub(r"\s+", "", h.text) in CONFIRM_BUTTON_WORDS]
        cancel = [h for h in perc.texts
                  if re.sub(r"\s+", "", h.text) in CANCEL_BUTTON_WORDS]
        if not confirm or not cancel:
            return None
        for hit in confirm:
            if not hit.rect.contains(action.x, action.y):
                continue
            reason = (
                f"{dialog['reason']}；下发前拦截：点击落在「{hit.text}」按钮 "
                f"({action.x}, {action.y}) 上，已阻断该次真实输入"
            )
            log.warning("不可逆点击总闸：%s", reason)
            if ctx is not None:
                ctx.ambiguity_refusals += 1
                ctx.ambiguity_last_reason = reason
                ctx.ambiguity_last_event = {
                    "keywords": list(CONFIRM_BUTTON_WORDS),
                    "candidate_count": len(dialog["confirm_rects"]),
                    "candidate_rects": dialog["confirm_rects"],
                    "expected_rects": dialog["cancel_rects"],
                    "matched_count": 0,
                    "reason": reason,
                }
                ctx.ambiguity_events.append(dict(ctx.ambiguity_last_event))
            self.bus.publish(
                Ev.CONTROL_REFUSED, level="warn",
                refusals=int(getattr(ctx, "ambiguity_refusals", 0) or 0),
                last_reason=reason,
                keywords=list(CONFIRM_BUTTON_WORDS),
                candidate_count=len(dialog["confirm_rects"]),
                candidate_rects=list(dialog["confirm_rects"]),
                expected_rects=list(dialog["cancel_rects"]),
                screen_id=decision.screen_id,
                task_id=getattr(ctx, "task_id", "") or "",
            )
            return Decision(
                action=Action.wait_for(0.4, reason="不可逆确认按钮：已阻断点击，等待人工复核"),
                screen_id=decision.screen_id, confidence=decision.confidence,
                reason=reason, source="guard",
                task_id=getattr(ctx, "task_id", "") or "",
            )
        return None

    def _publish_control_refusal(self, before: int, screen_id: str, task_id: str,
                                   ctx: TaskContext | None = None) -> int:
        """同名控件歧义导致拒绝点击时发事件（硬线相关的安全可见性）。

        返回本任务累计拒绝次数；没有新增就不发事件。
        计数挂在 TaskContext 上（每任务一份），不同任务/不同引擎互不污染。
        """
        after = int(getattr(ctx, "ambiguity_refusals", before) or before)
        if after <= before:
            return after
        reason = str(getattr(ctx, "ambiguity_last_reason", "") or "")
        detail = dict(getattr(ctx, "ambiguity_last_event", {}) or {})
        log.warning("同名控件歧义：拒绝点击（%s）", reason)
        self.bus.publish(
            Ev.CONTROL_REFUSED, level="warn",
            refusals=after, last_reason=reason,
            keywords=list(detail.get("keywords") or []),
            candidate_count=int(detail.get("candidate_count") or 0),
            candidate_rects=list(detail.get("candidate_rects") or []),
            expected_rects=list(detail.get("expected_rects") or []),
            screen_id=screen_id, task_id=task_id,
        )
        return after

    def _dump_frame(self, frame: Frame, tag: str) -> str:
        try:
            d = resolve(self.ecfg.frame_dump_dir) / tag
            d.mkdir(parents=True, exist_ok=True)
            p = d / f"{int(time.time()*1000)}_{frame.seq:06d}.png"
            cv2.imencode(".png", frame.image)[1].tofile(str(p))
            return str(p)
        except Exception as e:  # noqa: BLE001
            log.debug("保存帧失败: %s", e)
            return ""

    # ------------------------------------------------------------------ #
    def run_task(self, task: Task, max_steps: int | None = None) -> TaskProgress:
        """执行单个任务；同一 Engine 同时只允许一个任务循环。"""
        if not self._run_lock.acquire(blocking=False):
            message = "另一个任务正在运行，已拒绝并发启动"
            rejected = TaskProgress(task_id=task.id, status=TaskStatus.FAILED, message=message)
            self.bus.publish(
                Ev.ALERT,
                level="error",
                task_id=task.id,
                rejected=True,
                message=message,
            )
            return rejected
        try:
            return self._run_task_locked(task, max_steps=max_steps)
        finally:
            self._run_lock.release()

    def _run_task_locked(self, task: Task, max_steps: int | None = None) -> TaskProgress:
        """持有运行锁时执行任务。"""
        if hasattr(self.controller, "reset_stop"):
            self.controller.reset_stop()
        # 授权必须绑定任务：把当前任务 id 交给控制器，门禁会比对 grant.task。
        if hasattr(self.controller, "task_id"):
            self.controller.task_id = task.id
        task.begin()
        self.experience.start_run(task.id)
        ctx = TaskContext(task_id=task.id, task=task, options=dict(task.options),
                          progress={})
        ctx.snapshot_progress()
        task.on_start(ctx)
        self.state.current_task = task.id
        self.state.started_at = time.time()
        self.state.steps = 0
        self.state.running = True
        self.state.stop_requested = False
        self.state.human_takeover = False
        self._screen_counter.clear()
        self._no_change = 0
        self._prev_transition = None
        self.reward.reset()
        self.bus.publish(Ev.ENGINE, state="running", task=task.id)
        self.bus.publish(Ev.TASK, task_id=task.id, status="running", percent=0.0, message="开始执行")

        max_steps = max_steps or self.ecfg.max_steps_per_task
        status = TaskStatus.SUCCESS
        message = ""
        early = False
        hotkey = None
        try:
            if not self.capture.is_open:
                self.capture.open()
            if self.guard is not None:
                self.guard.bind_target(getattr(self.capture, "hwnd", None))
                if not self.guard.start():
                    raise SafetyAbortError("控制守卫启动失败，已停止任务")
            if getattr(self.capture, "hwnd", None):
                hotkey = HotkeyListener(
                    stop_key=str(self.cfg.get("safety.emergency_stop_hotkey", "f12")),
                    pause_key=str(self.cfg.get("safety.pause_hotkey", "f11")),
                    on_stop=self.request_stop,
                    on_pause=lambda on: self.pause(not self.state.paused),
                )
                hotkey.state.pause = self.state.paused
                if not hotkey.start():
                    raise SafetyAbortError("全局热键启动失败，已停止任务")
            self._check_safety()
            self.controller.open()
            subgoals = task.subgoals(ctx) or []
            total = len(subgoals)
            done = 0
            for i, sub in enumerate(subgoals):
                if self.state.stop_requested:
                    status, message = TaskStatus.PAUSED, "用户中止"
                    break
                if self.state.steps >= max_steps:
                    status, message = TaskStatus.FAILED, f"达到任务步数上限：{max_steps}"
                    break
                ctx.subgoal = sub
                ctx.subgoal_index = i
                self.state.current_subgoal = sub.name
                task.update_progress(percent=100.0 * i / max(total, 1), message=f"{sub.name}",
                                     steps_done=i, steps_total=total)
                self.bus.publish(Ev.TASK, task_id=task.id, status="running",
                                 percent=100.0 * i / max(total, 1), message=sub.name)
                ok = self._run_subgoal(task, ctx, sub, max_steps - self.state.steps)
                if ok:
                    done += 1
                    task.on_subgoal_done(ctx, sub)
                    ctx.snapshot_progress()
                    log.info("子目标达成：%s", sub.name)
                elif sub.optional:
                    log.info("可选子目标跳过：%s", sub.name)
                    done += 1
                else:
                    status = TaskStatus.FAILED
                    message = f"子目标未达成：{sub.name}"
                    break
                if task.is_complete(ctx):
                    log.info("任务提前完成：%s", task.id)
                    # 任务级完成条件已满足，剩余子目标不再需要；
                    # 否则会被下面的 done<total 判成失败（实测 main_story 三章全通、
                    # 目标 100% 达成，却报 "仅完成 4/5 个子目标" failed）。
                    early = True
                    break
            if early:
                done = total
            if status is TaskStatus.SUCCESS and total and done < total:
                status = TaskStatus.FAILED
                message = f"仅完成 {done}/{total} 个子目标"
            elif status is TaskStatus.SUCCESS:
                message = f"完成 {done}/{total} 个子目标"
        except RequestHumanTakeover as e:
            status, message = TaskStatus.FAILED, f"需要人工接管：{e}"
            self.state.human_takeover = True
            self.bus.publish(Ev.ALERT, level="error", message=message)
        except SafetyAbortError as e:
            status, message = TaskStatus.PAUSED, str(e)
        except (GameStuckError, TooManyClicksError) as e:
            status, message = TaskStatus.FAILED, f"{type(e).__name__}: {e}"
            self.bus.publish(Ev.ALERT, level="warn", message=message)
        except AstralPilotError as e:
            status, message = TaskStatus.FAILED, f"{type(e).__name__}: {e}"
            self.state.errors += 1
            log.exception("任务失败")
        except Exception as e:  # noqa: BLE001
            status, message = TaskStatus.FAILED, f"未预期错误 {type(e).__name__}: {e}"
            self.state.errors += 1
            log.exception("任务异常")
        finally:
            self.state.running = False
            self.state.started_at = 0.0
            self._prev_transition = None
            if hotkey is not None:
                hotkey.stop()
            if self.guard is not None:
                try:
                    self.guard.stop()
                except Exception:
                    log.exception("停止控制守卫失败")
            try:
                self.controller.close()
            except Exception:
                log.exception("关闭输入控制器失败")
            try:
                self.capture.close()
            except Exception:
                log.exception("关闭截图源失败")

        try:
            task.on_finish(ctx, status)
        except Exception as e:  # noqa: BLE001
            log.debug("on_finish 失败: %s", e)
        metrics = {
            "steps": self.state.steps,
            "reward_total": round(self.reward.total_reward, 3),
            "reward_by_component": dict(self.reward.cumulative),
            "screen_distribution": dict(sorted(self._screen_counter.items(), key=lambda kv: -kv[1])),
            "unknown_rate": round(self.estimator.stats["unknown"] / max(1, self.estimator.stats["calls"]), 4),
            "estimator": {k: v for k, v in self.estimator.stats.items() if k != "by_screen"},
            "perception": self.perception.report(),
            "planner": self.planner.report(),
            "q_updates": self.planner.policy.updates,
            "label_stats": self.experience.label_stats(),
            # 硬线相关：同名控件歧义而拒绝点击的次数（每任务计数）
            "ambiguity_refusals": int(ctx.ambiguity_refusals),
            "ambiguity_last_reason": str(ctx.ambiguity_last_reason or ""),
            "ambiguity_last_event": dict(ctx.ambiguity_last_event or {}),
            "ambiguity_events": list(ctx.ambiguity_events or []),
            "ambiguity_summary": summarize_ambiguity_events(list(ctx.ambiguity_events or [])),
        }
        if hasattr(self.controller, "take_feedback"):
            metrics["oracle_reward"] = round(sum(h.get("reward", 0.0) for h in self.history), 3)
        task.finish(status, message, metrics)
        self.experience.finish_run(status.value, self.state.steps, self.reward.total_reward, metrics)
        self.run_metrics = metrics
        truth_progress: dict[str, Any] = {}
        truth_reader = getattr(self.capture, "truth", None)
        if callable(truth_reader):
            truth_progress = {
                key: value
                for key, value in dict(truth_reader().get("progress", {})).items()
                if isinstance(value, (int, float, bool, str))
            }
        self.bus.publish(Ev.TASK, task_id=task.id, status=status.value,
                         percent=task.progress.percent, message=message, metrics=metrics,
                         truth_progress=truth_progress)
        self.bus.publish(Ev.ENGINE, state="idle")
        log.info("任务 %s 结束：%s（%d 步，奖励 %.2f）%s", task.id, status.value, self.state.steps,
                 self.reward.total_reward, message)
        return task.progress

    def _run_subgoal(self, task: Task, ctx: TaskContext, sub: SubGoal, max_steps: int) -> bool:
        t0 = time.time()
        steps = 0
        budget_end = self.state.steps + max_steps
        limit = min(sub.max_steps, self.ecfg.max_steps_per_subgoal, max_steps)
        consecutive_errors = 0
        while steps < limit and self.state.steps < budget_end:
            if time.time() - t0 > min(sub.timeout, self.ecfg.subgoal_timeout):
                log.warning("子目标超时：%s", sub.name)
                return False
            try:
                self.step(task, ctx, sub)
                consecutive_errors = 0
            except CaptureError as e:
                # 窗口最小化/被系统占用等是**可恢复**的：等待后重试，而不是直接判任务失败
                consecutive_errors += 1
                log.warning("截图失败（%s），第 %d 次重试", e, consecutive_errors)
                if consecutive_errors >= 8:
                    return False
                time.sleep(1.0)
                continue
            except (GameStuckError, TooManyClicksError) as e:
                consecutive_errors += 1
                log.warning("子目标 %s 遇到 %s（第 %d 次）", sub.name, type(e).__name__, consecutive_errors)
                if consecutive_errors >= 3:
                    return False
                self.planner.navigator.reset_explore()
                self._screen_counter.clear()
                continue
            except (SafetyAbortError, RequestHumanTakeover, CaptureError, TaskTimeoutError):
                raise
            except AstralPilotError as e:
                consecutive_errors += 1
                log.warning("子目标 %s 异常 %s（第 %d 次）", sub.name, e, consecutive_errors)
                if consecutive_errors >= 4:
                    return False
                continue
            steps += 1
            if sub.predicate is not None:
                try:
                    if sub.predicate(ctx):
                        return True
                except Exception as e:  # noqa: BLE001
                    log.debug("子目标谓词异常: %s", e)
            if sub.screen_id and ctx.screen_id == sub.screen_id and sub.predicate is None:
                return True
            if task.is_complete(ctx):
                return True
        return False

    # ------------------------------------------------------------------ #
    def steps(self, n: int = 50) -> list[dict[str, Any]]:
        return [r.to_dict() for r in list(self._pending)[-n:]]

    def report(self) -> dict[str, Any]:
        return {
            "state": {
                "running": self.state.running,
                "paused": self.state.paused,
                "steps": self.state.steps,
                "current_task": self.state.current_task,
                "current_subgoal": self.state.current_subgoal,
                "last_screen": self.state.last_screen,
                "errors": self.state.errors,
            },
            "perception": self.perception.report(),
            "estimator": {"calls": self.estimator.stats["calls"],
                          "unknown": self.estimator.stats["unknown"],
                          "agreed": self.estimator.stats["agreed"],
                          "avg_ms": round(self.estimator.avg_ms, 2)},
            "planner": self.planner.report(),
            "reward": self.reward.report(),
            "experience": self.experience.stats(),
            "history": list(self.history)[-20:],
        }


def dump_report(engine: Engine, path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(engine.report(), f, ensure_ascii=False, indent=2, default=str)
    return p
