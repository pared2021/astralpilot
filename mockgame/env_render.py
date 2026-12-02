"""渲染与布局 mixin：锚点实例布局（含扰动偏移/缩放抖动）、逻辑帧渲染、扰动后处理。"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from astralpilot.core.types import LOGICAL_H, LOGICAL_W, Rect

from mockgame import renderer_ui as rui
from mockgame import renderer_world as rw
from mockgame.screens import SPECS, AnchorInstance, AnchorSpec


@dataclass
class _Perturb:
    """扰动参数集合（全部可复现，受 env.seed 控制）。"""

    brightness: float = 0.0
    contrast: float = 0.0
    gamma: float = 1.0
    noise_sigma: float = 0.0
    blur: int = 0
    jpeg_quality: int = 0
    ui_shift_px: int = 0
    scale_jitter: float = 0.0
    popup_prob: float = 0.0
    network_error_prob: float = 0.0
    fps_overlay: bool = False


class RenderMixin:
    # ------------------------------------------------------------------ #
    # 渲染
    # ------------------------------------------------------------------ #
    def render(self) -> np.ndarray:
        return self._render_full()

    def get_terrain(self) -> np.ndarray:
        if self._terrain is None:
            self._terrain = rw.make_terrain(np.random.default_rng(self.seed + 777))
        return self._terrain

    def _render_logical(self) -> tuple[np.ndarray, list[dict]]:
        img = np.zeros((LOGICAL_H, LOGICAL_W, 3), np.uint8)
        texts: list[dict] = []
        s = self._screen
        if s in ("world", "interact_prompt"):
            rui.render_world(img, self, texts)
        elif s == "dialog":
            rui.render_dialog(img, self, texts)
        elif s == "cutscene":
            rui.render_cutscene(img, self, texts)
        elif s == "main_menu":
            rui.render_main_menu(img, self, texts)
        elif s == "login":
            rui.render_login(img, self, texts)
        elif s == "loading":
            rui.render_loading(img, self, texts)
        elif s == "battle":
            rui.render_battle(img, self, texts)
        elif s == "battle_victory":
            rui.render_battle_victory(img, self, texts)
        elif s == "phone_menu":
            rui.render_phone_menu(img, self, texts)
        elif s == "daily_training":
            rui.render_daily_training(img, self, texts)
        elif s == "daily_reward":
            rui.render_daily_reward(img, self, texts)
        elif s == "mail":
            rui.render_mail(img, self, texts)
        elif s == "assign":
            rui.render_assign(img, self, texts)
        elif s == "sign_in":
            rui.render_sign_in(img, self, texts)
        elif s == "map":
            rui.render_map(img, self, texts)
        elif s == "chest_reward":
            rui.render_chest_reward(img, self, texts)
        elif s == "reward_popup":
            rui.render_reward_popup(img, self, texts)
        elif s == "esc_menu":
            rui.render_esc_menu(img, self, texts)
        elif s == "stamina_farm":
            rui.render_stamina_farm(img, self, texts)
        elif s == "story_complete":
            rui.render_story_complete(img, self, texts)
        elif s == "unknown":
            rui.render_unknown(img, self, texts)
        else:  # popup / network_error 作为主界面时底下垫主菜单
            rui.render_main_menu(img, self, texts)
        if "popup" in self._overlays or (s == "popup" and "popup" not in self._overlays):
            rui.render_popup(img, self, texts)
        if "network_error" in self._overlays or (s == "network_error" and "network_error" not in self._overlays):
            rui.render_network_error(img, self, texts)
        if self._perturb.fps_overlay:
            img[50:96, 320:620] = (img[50:96, 320:620].astype(np.float32) * 0.35).astype(np.uint8)
            cv2.rectangle(img, (320, 50), (620, 96), (200, 60, 60), 2)
            fps = 55 + (self.step_index * 7) % 10
            rui.put_text(img, f"FPS:{fps} CPU:31% GPU:78%", 330, 58, 24, (80, 255, 120), record=None)
        return img, texts

    def _apply_perturb(self, img: np.ndarray) -> np.ndarray:
        p = self._perturb
        if p.contrast or p.brightness:
            img = np.clip(img.astype(np.float32) * (1.0 + p.contrast) + p.brightness * 255.0,
                          0, 255).astype(np.uint8)
        if abs(p.gamma - 1.0) > 1e-6:
            lut = np.clip(((np.arange(256) / 255.0) ** p.gamma) * 255, 0, 255).astype(np.uint8)
            img = cv2.LUT(img, lut)
        if p.blur > 0:
            k = p.blur * 2 + 1
            img = cv2.GaussianBlur(img, (k, k), 0)
        if p.noise_sigma > 0:
            noise_rng = np.random.default_rng(abs(self.seed) * 1000003 + self.step_index)
            noise = noise_rng.normal(0, p.noise_sigma, img.shape).astype(np.float32)
            img = np.clip(img.astype(np.float32) + noise, 0, 255).astype(np.uint8)
        if p.jpeg_quality > 0:
            ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, int(p.jpeg_quality)])
            if ok:
                img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        return img

    def _render_full(self) -> np.ndarray:
        img, texts = self._render_logical()
        self._last_texts = texts
        img = self._apply_perturb(img)
        if (self.width, self.height) != (LOGICAL_W, LOGICAL_H):
            img = cv2.resize(img, (self.width, self.height), interpolation=cv2.INTER_AREA
                             if self.width < LOGICAL_W else cv2.INTER_CUBIC)
        return img

    # ------------------------------------------------------------------ #
    # layout：锚点实例（含扰动偏移/缩放抖动）
    # ------------------------------------------------------------------ #
    def layout_rect(self, template_id: str) -> Rect:
        for a in self.layout:
            if a.template_id == template_id:
                return a.rect
        screen = template_id.split("/")[1]
        for spec in SPECS.get(screen, SPECS["unknown"]).anchors:
            if spec.template_id == template_id:
                return spec.rect
        return Rect(0, 0, 10, 10)

    def _jitter(self, rect: Rect) -> Rect:
        p = self._perturb
        x, y, w, h = rect.x + p.ui_shift_px, rect.y + p.ui_shift_px, rect.w, rect.h
        if p.scale_jitter > 0:
            s = 1.0 + self._rng.uniform(-p.scale_jitter, p.scale_jitter)
            nw, nh = max(8, round(w * s)), max(8, round(h * s))
            x, y = x + (w - nw) // 2, y + (h - nh) // 2
            w, h = nw, nh
        return Rect(x, y, w, h).clamped()

    def _add(self, out: list[AnchorInstance], spec: AnchorSpec, enabled: bool = True,
             text: str | None = None, jitter: bool = True) -> None:
        rect = self._jitter(spec.rect) if jitter else spec.rect
        out.append(AnchorInstance(spec.template_id, spec.screen_id, rect, spec.kind,
                                  spec.label, text if text is not None else spec.text, enabled))

    def _spec(self, screen: str, tid: str) -> AnchorSpec:
        for a in SPECS[screen].anchors:
            if a.template_id == f"mock/{screen}/{tid}":
                return a
        raise KeyError(tid)

    def _build_layout(self) -> None:
        L: list[AnchorInstance] = []
        s = self._screen
        sp = SPECS[s]
        it = self._active_interaction() if s == "world" else None
        for a in sp.anchors:
            tid = a.template_id.rsplit("/", 1)[1]
            en = True
            txt: str | None = None
            if s == "main_menu":
                if tid == "text_tracker":
                    txt = ("主线已全部完成" if self._progress["main_story_finished"]
                           else f"进行中：第{self._progress['main_story_chapter']}章")
            elif s == "dialog":
                node = self.dialog_node
                if tid.startswith("btn_option"):
                    idx = int(tid[-1]) - 1
                    if node is None or idx >= len(node.options):
                        continue
                    txt = node.options[idx][0]
                elif tid == "text_speaker":
                    txt = node.speaker if node else ""
            elif s == "battle":
                if tid == "text_round":
                    txt = f"回合 {(self.battle or {}).get('round', 1)}"
            elif s == "daily_training":
                if tid.startswith("btn_goto"):
                    i = int(tid[-1]) - 1
                    en = not self.daily_tasks[i]["done"]
                    txt = "已完成" if not en else "前往"
                elif tid == "btn_claim":
                    en = (self._progress["daily_training_points"] >= 500
                          and not self._progress["daily_reward_claimed"])
                    txt = "已领取" if self._progress["daily_reward_claimed"] else "领取奖励"
                elif tid == "text_points":
                    txt = f"{self._progress['daily_training_points']}/500"
            elif s == "mail":
                if tid == "btn_claim_all":
                    en = self._progress["mails_claimed"] == 0
            elif s == "assign":
                if tid == "btn_claim_all":
                    en = not self._progress["assign_claimed"]
                elif tid == "btn_dispatch_all":
                    en = self._progress["assign_claimed"] and not self._progress["assign_dispatched"]
            elif s == "sign_in":
                if tid == "btn_sign":
                    en = self._progress["signed_in_days"] == 0
                    txt = "已签到" if not en else "签到"
            elif s == "map":
                if tid.startswith("warp"):
                    i = int(tid[4:]) - 1
                    if i >= len(self._world.warps):
                        continue
                elif tid == "btn_teleport":
                    if self.selected_warp is None:
                        continue
            elif s == "reward_popup":
                if tid == "text_count":
                    txt = f"{self.pending_reward_name} x{self.pending_reward_count}"
            elif s == "stamina_farm":
                if tid == "text_stamina":
                    txt = f"剩余体力：{self._progress['stamina']}"
                elif tid == "text_count":
                    txt = f"挑战次数：{self._progress['farm_runs']}/6"
                elif tid == "btn_challenge":
                    en = self._progress["stamina"] >= 30
            elif s == "loading":
                if tid == "text_tip":
                    txt = {"daily_training": "正在完成实训任务…", "battle": "正在进入战斗…",
                           "world": "正在传送…", "main_menu": "正在加载地图资源…"}.get(
                               (self._load or {}).get("target", ""), "正在加载地图资源…")
            self._add(L, a, en, txt)
        if s == "world" and it is not None:
            self._add(L, self._spec("interact_prompt", "btn_action"), True, it["label"])
        if "popup" in self._overlays or s == "popup":
            for a in SPECS["popup"].anchors:
                tid = a.template_id.rsplit("/", 1)[1]
                self._add(L, a, True, self.popup_title if tid == "title" else None)
        if "network_error" in self._overlays or s == "network_error":
            for a in SPECS["network_error"].anchors:
                self._add(L, a, True)
        self.layout = L


