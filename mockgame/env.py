"""MockHSREnv：合成星穹铁道环境。

接受 astralpilot.core.types.Action（逻辑坐标 1920x1080），渲染 BGR 帧，
维护界面状态机 / 大世界 / 战斗 / 每日任务进度，输出多标签真值与稀疏奖励。
时间语义：虚拟时钟 env.elapsed，WAIT / HOLD_MOVE(duration) 推进时钟，
loading / cutscene / 开箱动画按虚拟时钟自动结束，绝不 time.sleep。
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any, ClassVar

import numpy as np

from astralpilot.core.types import Action, ActionKind

from mockgame.dialogs import first_node, get_node
from mockgame.env_actions import (BASE_DT, R_CHEST, R_DAILY_TASK, R_INVALID,
                                  R_POPUP_IGNORED, R_STUCK, _CHAPTER_CAPTIONS,
                                  _DAILY_TASK_NAMES, ActionsMixin)
from mockgame.env_render import RenderMixin, _Perturb
from mockgame.screens import (OVERLAY_IDS, SCREEN_IDS, SPECS, AnchorInstance,
                              AnchorSpec)
from mockgame.world import Chest, Enemy, Harvest, Npc, WorldState, make_world


@dataclass
class Obs:
    frame: np.ndarray
    reward: float
    done: bool
    info: dict


class MockHSREnv(ActionsMixin, RenderMixin):
    """合成星穹铁道环境（健身房）。渲染始终在逻辑 1920x1080 空间完成后缩放输出，
    因此 Action 的逻辑坐标无需换算即可命中测试。"""

    SCREEN_IDS: ClassVar[list[str]] = list(SCREEN_IDS)
    OVERLAY_IDS: ClassVar[list[str]] = list(OVERLAY_IDS)

    def __init__(self, seed: int = 0, width: int = 1920, height: int = 1080,
                 scenario: str = "sandbox", difficulty: str = "normal",
                 minimap_north_up: bool = True) -> None:
        self.seed = int(seed)
        self.width = int(width)
        self.height = int(height)
        self.scenario = scenario
        self.difficulty = difficulty
        #: 小地图约定：True=north-up（真实游戏，RESEARCH §4.1）；False=heading-up（鲁棒性对照）
        self.minimap_north_up = bool(minimap_north_up)
        self._rng = random.Random(seed)
        self._terrain: np.ndarray | None = None
        self._perturb = _Perturb()
        self.elapsed = 0.0
        self.step_index = 0
        self.layout: list[AnchorInstance] = []
        self.unknown_variant = 0
        self.popup_title = "活动公告"
        self._last_frame: np.ndarray | None = None
        self._last_info: dict = {}
        self.reset(scenario)

    # ------------------------------------------------------------------ #
    # 属性
    # ------------------------------------------------------------------ #
    @property
    def screen_id(self) -> str:
        if "popup" in self._overlays:
            return "popup"
        if "network_error" in self._overlays:
            return "network_error"
        return self._screen

    @property
    def screen_labels(self) -> dict[str, float]:
        labels = {self._screen: 1.0}
        if self._screen == "world" and self._active_interaction() is not None:
            labels["interact_prompt"] = 1.0
        for ov in ("popup", "network_error"):
            if ov in self._overlays:
                labels[ov] = 1.0
        return labels

    @property
    def world(self) -> WorldState:
        return self._world

    @property
    def progress(self) -> dict:
        return self._progress

    @property
    def specs(self) -> dict[str, Any]:
        return SPECS

    # ------------------------------------------------------------------ #
    # reset
    # ------------------------------------------------------------------ #
    def reset(self, scenario: str | None = None) -> Obs:
        if scenario:
            self.scenario = scenario
        self._rng = random.Random(self.seed)
        self.elapsed = 0.0
        self.step_index = 0
        self._world = make_world(self.scenario, self._rng)
        self._progress = {
            "daily_training_points": 0, "daily_tasks_done": [], "daily_reward_claimed": False,
            "mails_claimed": 0, "assign_claimed": False, "assign_dispatched": False,
            "signed_in_days": 0, "chests_opened": 0,
            "chests_total": len(self._world.chests), "enemies_killed": 0,
            "harvests_taken": 0, "main_story_chapter": 1, "main_story_finished": False,
            "stamina": 240, "stamina_spent": 0, "farm_runs": 0, "total_steps": 0,
        }
        self._screen = "login"
        self._overlays: set[str] = set()
        self._back_stack: list[str] = []
        self._dialog_id = ""
        self._dialog_node_id = ""
        self.dialog_auto = False
        self.dialog_fast = False
        self._dialog_next_at = 0.0
        self.battle: dict | None = None
        self._victory_return = "world"
        self._load: dict | None = None
        self._cutscene_start = 0.0
        self._cutscene_dur = 3.0
        self.cutscene_caption = ""
        self._pending_chest: Chest | None = None
        self._chest_anim_end = -1.0
        self.pending_chest_tier = "normal"
        self.pending_reward_name = ""
        self.pending_reward_count = 0
        self._reward_return = "world"
        self.selected_warp: int | None = None
        self.daily_tasks = [{"id": f"task{i}", "name": n, "done": False}
                            for i, n in enumerate(_DAILY_TASK_NAMES, 1)]
        self._reason = "reset"
        self._pending_reward = 0.0
        self._last_texts: list = []
        self._steps_in_state = 0
        self._last_sig: tuple = ()
        self._perturb = _Perturb()
        if self.scenario == "stress":
            self.set_perturbation(popup_prob=0.15, network_error_prob=0.05,
                                  fps_overlay=True, ui_shift_px=6)
        if self.scenario == "main_story":
            self._world.px, self._world.py = self._world.story_x, self._world.story_y - 3.0
        self._build_layout()
        return self._make_obs(0.0)

    def close(self) -> None:
        self._terrain = None
        self._last_frame = None

    # ------------------------------------------------------------------ #
    # 扰动
    # ------------------------------------------------------------------ #
    def set_perturbation(self, *, brightness: float = 0.0, contrast: float = 0.0,
                         gamma: float = 1.0, noise_sigma: float = 0.0, blur: int = 0,
                         jpeg_quality: int = 0, ui_shift_px: int = 0,
                         scale_jitter: float = 0.0, popup_prob: float = 0.0,
                         network_error_prob: float = 0.0, fps_overlay: bool = False) -> None:
        self._perturb = _Perturb(brightness, contrast, gamma, noise_sigma, blur,
                                 jpeg_quality, ui_shift_px, scale_jitter,
                                 popup_prob, network_error_prob, fps_overlay)
        self._build_layout()

    # ------------------------------------------------------------------ #
    # step
    # ------------------------------------------------------------------ #
    def step(self, action: Action) -> Obs:
        self.step_index += 1
        self._progress["total_steps"] += 1
        dt = BASE_DT
        if action.kind is ActionKind.WAIT:
            dt = max(0.0, float(action.wait))
        elif action.kind is ActionKind.HOLD_MOVE:
            dt = min(3.0, max(0.0, float(action.duration)))
        self.elapsed += dt

        reward = 0.0
        self._reason = ""
        # 随机叠加层注入（可复现：受 seed 控制的 rng）
        self._maybe_inject_overlays()
        # 时钟驱动的自动转移
        self._tick()

        kind = action.kind
        if "popup" in self._overlays:
            reward += self._handle_popup_overlay(action)
        elif "network_error" in self._overlays:
            self._handle_network_overlay(action)
        elif kind is ActionKind.WAIT or kind is ActionKind.NOOP:
            self._reason = self._reason or "等待/空操作"
        elif kind in (ActionKind.CLICK, ActionKind.DOUBLE_CLICK, ActionKind.RIGHT_CLICK):
            reward += self._handle_click(int(action.x), int(action.y), kind)
        elif kind is ActionKind.KEY:
            reward += self._handle_key(action.key.lower())
        elif kind is ActionKind.HOLD_MOVE:
            reward += self._handle_hold_move(action)
        elif kind is ActionKind.MOVE:
            reward += self._handle_move(action)
        elif kind is ActionKind.DRAG:
            reward += self._handle_move(Action(ActionKind.MOVE, dx=int(action.x2 - action.x)))
        elif kind in (ActionKind.KEY_DOWN, ActionKind.KEY_UP, ActionKind.SCROLL, ActionKind.TEXT):
            self._reason = self._reason or f"{kind.value}（无状态影响）"
        else:
            reward += R_INVALID
            self._reason = "无效动作：不支持的输入"

        if not self._reason:
            self._reason = "无操作"
        # 自动转移可能在动作之后再次触发（例如移动引发 aggro）
        self._tick()
        reward += self._stuck_penalty()
        self._build_layout()
        return self._make_obs(reward)

    # ------------------------------------------------------------------ #
    # info / obs
    # ------------------------------------------------------------------ #
    def _nearby(self) -> list[dict]:
        w = self._world
        out: list[dict] = []
        for c in w.chests:
            if not c.opened:
                d = w.dist_to(c.x, c.y)
                if d <= 25.0:
                    out.append({"kind": "chest", "id": c.id, "dist": round(d, 2),
                                "bearing": round(w.relative_bearing(c.x, c.y), 1)})
        for h in w.harvests:
            if not h.taken:
                d = w.dist_to(h.x, h.y)
                if d <= 25.0:
                    out.append({"kind": "harvest", "id": h.id, "dist": round(d, 2),
                                "bearing": round(w.relative_bearing(h.x, h.y), 1)})
        for n in w.npcs:
            d = w.dist_to(n.x, n.y)
            if d <= 25.0:
                out.append({"kind": "npc", "id": n.id, "dist": round(d, 2),
                            "bearing": round(w.relative_bearing(n.x, n.y), 1)})
        for e in w.enemies:
            if e.alive:
                d = w.dist_to(e.x, e.y)
                if d <= e.aggro * 2.5:
                    out.append({"kind": "enemy", "id": e.id, "dist": round(d, 2),
                                "bearing": round(w.relative_bearing(e.x, e.y), 1)})
        if not self._progress["main_story_finished"]:
            d = w.dist_to(w.story_x, w.story_y)
            if d <= 40.0:
                out.append({"kind": "story", "id": "story_point", "dist": round(d, 2),
                            "bearing": round(w.relative_bearing(w.story_x, w.story_y), 1)})
        out.sort(key=lambda i: i["dist"])
        return out

    def _make_obs(self, reward: float) -> Obs:
        frame = self._render_full()
        texts = self._last_texts
        w = self._world
        info = {
            "screen_id": self.screen_id,
            "screen_labels": dict(self.screen_labels),
            "anchors": [a.to_dict() for a in self.layout],
            "texts": texts,
            "world": {"px": round(w.px, 3), "py": round(w.py, 3),
                      "heading": round(w.heading % 360.0, 2), "speed": w.speed,
                      "nearby": self._nearby()},
            "progress": dict(self._progress),
            "step_index": self.step_index,
            "elapsed": round(self.elapsed, 3),
            "reason": self._reason,
            "battle": dict(self.battle) if self.battle else None,
            "available_interactions": [i["label"] for i in
                                       (self._interact_candidates() if self._screen == "world" else [])],
        }
        done = bool(self._progress["main_story_finished"] and self._progress["daily_reward_claimed"])
        self._last_frame = frame
        self._last_info = info
        return Obs(frame=frame, reward=float(reward), done=done, info=info)

    # ------------------------------------------------------------------ #
    # 交互查询
    # ------------------------------------------------------------------ #
    def _interact_candidates(self) -> list[dict]:
        cands = self._world.interactables()
        if self._progress["main_story_finished"]:
            cands = [i for i in cands if i["kind"] != "story"]
        return cands

    def _active_interaction(self) -> dict | None:
        cands = self._interact_candidates()
        return cands[0] if cands else None

    @property
    def dialog_node(self) -> DialogNode | None:
        return get_node(self._dialog_id, self._dialog_node_id)

    def loading_progress(self) -> float:
        if not self._load:
            return 0.0
        return min(1.0, max(0.0, (self.elapsed - self._load["start"]) / self._load["dur"]))

    def cutscene_progress(self) -> float:
        return min(1.0, max(0.0, (self.elapsed - self._cutscene_start) / self._cutscene_dur))

    def chest_anim_progress(self) -> float | None:
        if self._chest_anim_end < 0:
            return None
        return min(1.0, max(0.0, (self._chest_anim_end - self.elapsed) / 0.5))

    # ------------------------------------------------------------------ #
    # 时钟驱动的自动转移
    # ------------------------------------------------------------------ #
    def _tick(self) -> None:
        # loading 完成
        if self._load and self.elapsed >= self._load["end"]:
            ld = self._load
            self._load = None
            self._screen = ld["target"]
            self._reason = f"加载完成，进入 {ld['target']}"
            post = ld.get("post")
            if post and post[0] == "task":
                i = post[1]
                if not self.daily_tasks[i]["done"]:
                    self.daily_tasks[i]["done"] = True
                    self._progress["daily_training_points"] += 100
                    self._progress["daily_tasks_done"].append(self.daily_tasks[i]["id"])
                    self._pending_reward += R_DAILY_TASK
                    self._reason = f"实训任务{i + 1}完成 +100活跃度"
            elif post and post[0] == "teleport":
                name, wx, wy = self._world.warps[post[1]]
                self._world.px, self._world.py = wx, wy
                self.selected_warp = None
                self._reason = f"传送至 {name}"
            elif post and post[0] == "battle":
                self._start_battle(post[1], None)
        # cutscene 播完 -> 战斗
        if self._screen == "cutscene" and self.elapsed >= self._cutscene_start + self._cutscene_dur:
            self._reason = "过场动画结束，进入战斗"
            self._start_battle("story", None)
        # 开箱动画完成 -> chest_reward
        if self._screen == "world" and 0 <= self._chest_anim_end <= self.elapsed:
            self._chest_anim_end = -1.0
            c = self._pending_chest
            self._pending_chest = None
            if c is not None:
                self.pending_chest_tier = c.tier
                self._progress["chests_opened"] += 1
                self._pending_reward += R_CHEST
                self._goto("chest_reward")
                self._reason = f"开启宝箱 {c.id}（{c.tier}）"
        # 战斗自动推进
        if self._screen == "battle" and self.battle and self.battle["auto"]:
            if self.elapsed >= self.battle["next_round_at"]:
                self._advance_round()
        # 对话自动推进
        if self._screen == "dialog" and self.dialog_auto and self.elapsed >= self._dialog_next_at:
            self._dialog_advance_auto()

    # ------------------------------------------------------------------ #
    # 叠加层
    # ------------------------------------------------------------------ #
    def _maybe_inject_overlays(self) -> None:
        p = self._perturb
        if self._screen in ("login", "loading"):
            return
        if p.popup_prob > 0 and "popup" not in self._overlays and self._rng.random() < p.popup_prob:
            self._overlays.add("popup")
            self.popup_title = self._rng.choice(["活动公告", "版本更新", "签到提醒"])
            self._reason = f"随机弹出{self.popup_title}"
        if (p.network_error_prob > 0 and not self._overlays
                and self._rng.random() < p.network_error_prob):
            self._overlays.add("network_error")
            self._reason = "随机触发网络异常"

    def _handle_popup_overlay(self, action: Action) -> float:
        if action.kind in (ActionKind.CLICK, ActionKind.DOUBLE_CLICK):
            inst = self._hit(action.x, action.y)
            if inst and inst.template_id == "mock/popup/btn_close":
                self._overlays.discard("popup")
                self._reason = "关闭弹窗"
                return 0.0
        if action.kind in (ActionKind.WAIT, ActionKind.NOOP):
            self._reason = "等待（弹窗遮挡中）"
            return 0.0
        self._reason = "popup 未关闭继续操作"
        return R_POPUP_IGNORED

    def _handle_network_overlay(self, action: Action) -> None:
        if action.kind in (ActionKind.CLICK, ActionKind.DOUBLE_CLICK):
            inst = self._hit(action.x, action.y)
            if inst and inst.template_id == "mock/network_error/btn_reconnect":
                self._overlays.discard("network_error")
                self._start_loading(self._screen)
                self._reason = "重新连接，进入加载"
                return
        if action.kind in (ActionKind.WAIT, ActionKind.NOOP):
            self._reason = "等待（网络异常中）"
        else:
            self._reason = "网络异常，操作被忽略"

    # ------------------------------------------------------------------ #
    # 导航辅助
    # ------------------------------------------------------------------ #
    def _goto(self, screen: str, push: bool = False) -> None:
        if push and self._screen != screen:
            self._back_stack.append(self._screen)
        self._screen = screen
        self._steps_in_state = 0
        self._last_sig = ()

    def _back(self) -> None:
        target = self._back_stack.pop() if self._back_stack else "main_menu"
        if target == self._screen:
            target = "main_menu"
        self._screen = target
        self._steps_in_state = 0
        self._last_sig = ()

    def _start_loading(self, target: str, post: tuple | None = None) -> None:
        dur = self._rng.uniform(0.8, 2.0)
        self._load = {"target": target, "start": self.elapsed, "dur": dur,
                      "end": self.elapsed + dur, "post": post}
        self._screen = "loading"
        self._steps_in_state = 0
        self._last_sig = ()

    def _open_reward_popup(self, name: str, count: int, return_screen: str) -> None:
        self.pending_reward_name = name
        self.pending_reward_count = count
        self._reward_return = return_screen
        self._goto("reward_popup")

    # ------------------------------------------------------------------ #
    # 卡死惩罚
    # ------------------------------------------------------------------ #
    def _state_signature(self) -> tuple:
        p = self._progress
        sig = [self.screen_id, len(self._overlays), self._dialog_node_id,
               int(self.loading_progress() * 10), self.pending_reward_count,
               p["daily_training_points"], p["chests_opened"], p["enemies_killed"],
               p["harvests_taken"], p["mails_claimed"], p["signed_in_days"],
               p["main_story_chapter"], p["farm_runs"], p["stamina"]]
        if self.battle:
            sig.append(("battle", self.battle["round"], self.battle["auto"]))
        if self._screen == "world":
            w = self._world
            sig.append(("pos", int(w.px), int(w.py), int(w.heading)))
        return tuple(map(str, sig))

    def _stuck_penalty(self) -> float:
        extra = self._pending_reward
        self._pending_reward = 0.0
        sig = self._state_signature()
        if sig != self._last_sig:
            self._last_sig = sig
            self._steps_in_state = 0
        else:
            self._steps_in_state += 1
        penalty = R_STUCK if self._steps_in_state > 20 else 0.0
        if penalty:
            self._reason += f"｜卡在同一界面 {self._steps_in_state} 步"
        return extra + penalty

    # ------------------------------------------------------------------ #
    # 强制界面（自检 / 数据集导出专用）
    # ------------------------------------------------------------------ #
    def force_screen(self, screen_id: str, **kw: Any) -> None:
        """把环境置入指定界面（含所需子状态），用于渲染自检与数据集导出。"""
        self._overlays = set()
        self._load = None
        self.battle = None
        self._chest_anim_end = -1.0
        self._pending_chest = None
        if screen_id == "popup":
            self._screen = kw.get("base", "main_menu")
            self._overlays.add("popup")
            self.popup_title = kw.get("title", "活动公告")
        elif screen_id == "network_error":
            self._screen = kw.get("base", "world")
            self._overlays.add("network_error")
        elif screen_id == "interact_prompt":
            self._screen = "world"
            w = self._world
            label = kw.get("label", "开启宝箱")
            h = math.radians(w.heading)
            tx, ty = w.px + 2.0 * math.sin(h), w.py + 2.0 * math.cos(h)
            if label.startswith("开启"):
                w.chests.append(Chest(f"force_chest_{len(w.chests)}", tx, ty,
                                      tier=kw.get("tier", "normal")))
            elif label.startswith("采集"):
                w.harvests.append(Harvest(f"force_harvest_{len(w.harvests)}", tx, ty))
            elif label.startswith("对话"):
                w.npcs.append(Npc(f"force_npc_{len(w.npcs)}", tx, ty, "npc_himeko", "姬子"))
            else:
                w.story_x, w.story_y = tx, ty
                self._progress["main_story_finished"] = False
        elif screen_id == "dialog":
            self._screen = "dialog"
            self._dialog_id = kw.get("dialog_id", "story_ch1")
            node = first_node(self._dialog_id)
            self._dialog_node_id = kw.get("node_id", node.id if node else "")
            self.dialog_auto = False
        elif screen_id == "battle":
            self._screen = "battle"
            self._start_battle(kw.get("kind", "aggro"), None)
            self.battle["round"] = kw.get("round", 2)
            self.battle["hp_frac"] = kw.get("hp_frac", 0.6)
            self.battle["hp"] = int(self.battle["hp_max"] * self.battle["hp_frac"])
            self.battle["auto"] = kw.get("auto", False)
        elif screen_id == "cutscene":
            self._screen = "cutscene"
            self.cutscene_caption = kw.get("caption", _CHAPTER_CAPTIONS[1])
            self._cutscene_start = self.elapsed
            self._cutscene_dur = 3.0
        elif screen_id == "loading":
            self._start_loading(kw.get("target", "main_menu"))
        elif screen_id == "chest_reward":
            self._screen = "chest_reward"
            self.pending_chest_tier = kw.get("tier", "normal")
        elif screen_id == "reward_popup":
            self._screen = "reward_popup"
            self.pending_reward_name = kw.get("name", "星琼")
            self.pending_reward_count = kw.get("count", 10)
            self._reward_return = "world"
        elif screen_id == "unknown":
            self._screen = "unknown"
            self.unknown_variant = kw.get("variant", 0)
        elif screen_id == "story_complete":
            self._screen = "story_complete"
        elif screen_id == "daily_training":
            self._screen = "daily_training"
            for i in range(kw.get("tasks_done", 0)):
                if i < len(self.daily_tasks):
                    self.daily_tasks[i]["done"] = True
            self._progress["daily_training_points"] = 100 * kw.get("tasks_done", 0)
        elif screen_id == "map":
            self._screen = "map"
            self.selected_warp = kw.get("selected", None)
        else:
            self._screen = screen_id
        self._steps_in_state = 0
        self._last_sig = ()
        self._build_layout()

