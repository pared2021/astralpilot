"""环境自检：python -m mockgame.selftest

覆盖：24 界面 x 3 分辨率渲染、中文文本渲染、黄金路径（每条 scenario 可通关性证明）、
小地图朝向几何、移动语义、锚点命中、确定性、渲染性能、预览图导出。
全部通过退出码 0，任何断言失败退出码非 0。
"""

from __future__ import annotations

import math
import sys
import time
import traceback
from pathlib import Path

import cv2
import numpy as np

from astralpilot.core.types import Action

from mockgame import MockHSREnv
from mockgame.assets_export import _prepare_screen
from mockgame.screens import SCREEN_IDS

PREVIEW_DIR = Path("data/mock_preview")


# --------------------------------------------------------------------------- #
# 黄金路径基础设施（"完美玩家"：可直接读 env.world 真值做导航）
# --------------------------------------------------------------------------- #
class G:
    """包装 env.step，累计 reward 并统计 popup 出现次数。"""

    def __init__(self, env: MockHSREnv) -> None:
        self.env = env
        self.reward = 0.0
        self.popups = 0
        self.net_errors = 0

    def step(self, a: Action):
        obs = self.env.step(a)
        self.reward += obs.reward
        labels = obs.info["screen_labels"]
        if "popup" in labels:
            self.popups += 1
        if "network_error" in labels:
            self.net_errors += 1
        return obs


def _anchor(obs, suffix: str) -> tuple[int, int] | None:
    for a in obs.info["anchors"]:
        if a["template_id"].endswith(suffix):
            r = a["rect"]
            return (r["x"] + r["w"] // 2, r["y"] + r["h"] // 2)
    return None


def _click_anchor(obs, suffix: str) -> Action:
    c = _anchor(obs, suffix)
    assert c is not None, f"找不到锚点 {suffix}（screen={obs.info['screen_id']}）"
    return Action.click(*c)


def settle(g: G, obs, pred=None, max_steps: int = 150):
    """推进直到 pred(obs)；期间自动关闭 popup、重连 network_error、等待 loading。"""
    env = g.env
    n = 0
    while n < max_steps:
        labels = obs.info["screen_labels"]
        sid = obs.info["screen_id"]
        if "popup" in labels:
            obs = g.step(_click_anchor(obs, "popup/btn_close"))
            n += 1
            continue
        if "network_error" in labels:
            obs = g.step(_click_anchor(obs, "network_error/btn_reconnect"))
            n += 1
            continue
        if pred is not None and pred(obs):
            return obs
        if pred is None and sid != "loading":
            return obs
        obs = g.step(Action.wait_for(0.25))
        n += 1
    return obs


def handle_battle(g: G, obs):
    obs = settle(g, obs)
    if obs.info["screen_id"] != "battle":
        return obs
    obs = g.step(_click_anchor(obs, "battle/btn_auto"))
    obs = settle(g, obs, pred=lambda o: o.info["screen_id"] != "battle", max_steps=200)
    if obs.info["screen_id"] == "battle_victory":
        obs = g.step(Action.click(960, 540))
    return obs


def goto_point(g: G, obs, tx: float, ty: float, stop: float = 2.5, budget: int = 120):
    """在 world 中走到目标点附近；途中处理弹窗与 aggro 战斗。"""
    env = g.env
    n = 0
    while n < budget:
        obs = settle(g, obs)
        sid = obs.info["screen_id"]
        if sid == "battle":
            obs = handle_battle(g, obs)
            n += 1
            continue
        if sid != "world":
            return obs
        w = obs.info["world"]
        dx, dy = tx - w["px"], ty - w["py"]
        d = math.hypot(dx, dy)
        if d <= stop:
            return obs
        target = math.degrees(math.atan2(dx, dy)) % 360
        diff = (target - w["heading"] + 180) % 360 - 180
        if abs(diff) > 6:
            obs = g.step(Action.turn(dx=int(max(-400, min(400, diff / 0.16)))))
        else:
            t = min((d - stop) / w["speed"], 3.0)
            obs = g.step(Action.hold_move(["w"], max(0.05, t)))
        n += 1
    return obs


def run_dialog(g: G, obs, budget: int = 60):
    n = 0
    while obs.info["screen_id"] == "dialog" and n < budget:
        opts = [a for a in obs.info["anchors"] if "btn_option" in a["template_id"]]
        if opts:
            r = opts[0]["rect"]
            obs = g.step(Action.click(r["x"] + r["w"] // 2, r["y"] + r["h"] // 2))
        else:
            obs = g.step(_click_anchor(obs, "dialog/box_main"))
        n += 1
    return obs


def open_chest(g: G, obs, c):
    obs = goto_point(g, obs, c.x, c.y, stop=2.0)
    if obs.info["screen_id"] != "world":
        return obs
    obs = g.step(Action.press("f"))
    obs = settle(g, obs, pred=lambda o: o.info["screen_id"] == "chest_reward", max_steps=30)
    if obs.info["screen_id"] == "chest_reward":
        obs = g.step(_click_anchor(obs, "chest_reward/btn_close"))
    return settle(g, obs)


def take_harvest(g: G, obs, h):
    obs = goto_point(g, obs, h.x, h.y, stop=1.5)
    if obs.info["screen_id"] != "world":
        return obs
    obs = g.step(Action.press("f"))
    obs = settle(g, obs, pred=lambda o: o.info["screen_id"] == "reward_popup", max_steps=20)
    if obs.info["screen_id"] == "reward_popup":
        obs = g.step(_click_anchor(obs, "reward_popup/btn_confirm"))
    return settle(g, obs)


def kill_enemy(g: G, obs, e):
    obs = goto_point(g, obs, e.x, e.y, stop=6.0, budget=80)
    k = 0
    while e.alive and obs.info["screen_id"] == "world" and k < 16:
        obs = g.step(Action.hold_move(["w"], 0.5))
        obs = settle(g, obs)
        if obs.info["screen_id"] == "battle":
            obs = handle_battle(g, obs)
        k += 1
    if obs.info["screen_id"] == "battle":
        obs = handle_battle(g, obs)
    return obs


def start_game(g: G):
    obs = g.env.reset()
    obs = settle(g, obs)
    obs = g.step(_click_anchor(obs, "login/btn_start"))
    return settle(g, obs, pred=lambda o: o.info["screen_id"] == "main_menu", max_steps=60)


def do_sign_in(g: G, obs):
    obs = g.step(_click_anchor(obs, "main_menu/btn_phone"))
    obs = settle(g, obs)
    obs = g.step(_click_anchor(obs, "phone_menu/icon_sign"))
    obs = settle(g, obs)
    assert obs.info["screen_id"] == "sign_in", obs.info["screen_id"]
    obs = g.step(_click_anchor(obs, "sign_in/btn_sign"))
    obs = g.step(_click_anchor(obs, "sign_in/btn_back"))
    return settle(g, obs)  # -> phone_menu


# --------------------------------------------------------------------------- #
# 各 scenario 黄金路径
# --------------------------------------------------------------------------- #
def golden_sandbox(env: MockHSREnv) -> dict:
    g = G(env)
    obs = start_game(g)
    obs = do_sign_in(g, obs)
    # 体力刷本一次
    obs = g.step(Action.press("esc"))            # phone_menu -> main_menu
    obs = settle(g, obs)
    obs = g.step(_click_anchor(obs, "main_menu/btn_farm"))
    obs = settle(g, obs)
    assert obs.info["screen_id"] == "stamina_farm"
    obs = g.step(_click_anchor(obs, "stamina_farm/btn_challenge"))
    obs = settle(g, obs, pred=lambda o: o.info["screen_id"] == "battle", max_steps=60)
    obs = handle_battle(g, obs)
    obs = settle(g, obs)
    assert obs.info["screen_id"] == "stamina_farm", obs.info["screen_id"]
    # 大世界：开 1 宝箱、采 1 材料、和 NPC 聊一次
    obs = g.step(_click_anchor(obs, "stamina_farm/btn_back"))
    obs = settle(g, obs)
    obs = g.step(_click_anchor(obs, "main_menu/btn_adventure"))
    obs = settle(g, obs)
    assert obs.info["screen_id"] == "world"
    c = min((c for c in env.world.chests if not c.opened),
            key=lambda c: env.world.dist_to(c.x, c.y))
    obs = open_chest(g, obs, c)
    h = min((h for h in env.world.harvests if not h.taken),
            key=lambda h: env.world.dist_to(h.x, h.y))
    obs = take_harvest(g, obs, h)
    npc = min(env.world.npcs, key=lambda n: env.world.dist_to(n.x, n.y))
    obs = goto_point(g, obs, npc.x, npc.y, stop=2.0)
    obs = g.step(Action.press("f"))
    obs = run_dialog(g, obs)
    if obs.info["screen_id"] == "reward_popup":
        obs = g.step(_click_anchor(obs, "reward_popup/btn_confirm"))
    obs = settle(g, obs, pred=lambda o: o.info["screen_id"] == "world", max_steps=30)
    p = env.progress
    assert p["signed_in_days"] >= 1, "签到失败"
    assert p["farm_runs"] >= 1 and p["stamina_spent"] >= 30, "刷本失败"
    assert p["chests_opened"] >= 1, "开箱失败"
    assert p["harvests_taken"] >= 1, "采集失败"
    return {"g": g, "obs": obs}


def golden_daily(env: MockHSREnv) -> dict:
    g = G(env)
    obs = start_game(g)
    obs = g.step(_click_anchor(obs, "main_menu/btn_phone"))
    obs = settle(g, obs)
    obs = g.step(_click_anchor(obs, "phone_menu/icon_daily"))
    obs = settle(g, obs)
    assert obs.info["screen_id"] == "daily_training"
    for i in range(1, 6):
        obs = g.step(_click_anchor(obs, f"daily_training/btn_goto{i}"))
        obs = settle(g, obs, pred=lambda o: o.info["screen_id"] == "daily_training", max_steps=60)
    assert env.progress["daily_training_points"] == 500, env.progress["daily_training_points"]
    obs = g.step(_click_anchor(obs, "daily_training/btn_claim"))
    obs = settle(g, obs)
    assert obs.info["screen_id"] == "daily_reward"
    obs = g.step(_click_anchor(obs, "daily_reward/btn_confirm"))
    obs = settle(g, obs)
    # 邮件
    obs = g.step(_click_anchor(obs, "daily_training/btn_back"))
    obs = settle(g, obs)
    obs = g.step(_click_anchor(obs, "phone_menu/icon_mail"))
    obs = settle(g, obs)
    obs = g.step(_click_anchor(obs, "mail/btn_claim_all"))
    obs = settle(g, obs, pred=lambda o: o.info["screen_id"] == "reward_popup")
    obs = g.step(_click_anchor(obs, "reward_popup/btn_confirm"))
    obs = settle(g, obs)
    assert obs.info["screen_id"] == "mail"
    obs = g.step(_click_anchor(obs, "mail/btn_back"))
    obs = settle(g, obs)
    # 派遣
    obs = g.step(_click_anchor(obs, "phone_menu/icon_assign"))
    obs = settle(g, obs)
    obs = g.step(_click_anchor(obs, "assign/btn_claim_all"))
    obs = settle(g, obs, pred=lambda o: o.info["screen_id"] == "reward_popup")
    obs = g.step(_click_anchor(obs, "reward_popup/btn_confirm"))
    obs = settle(g, obs)
    obs = g.step(_click_anchor(obs, "assign/btn_dispatch_all"))
    obs = settle(g, obs)
    obs = g.step(_click_anchor(obs, "assign/btn_back"))
    obs = settle(g, obs)
    # 签到
    obs = g.step(_click_anchor(obs, "phone_menu/icon_sign"))
    obs = settle(g, obs)
    obs = g.step(_click_anchor(obs, "sign_in/btn_sign"))
    p = env.progress
    assert p["daily_reward_claimed"], "实训奖励未领取"
    assert p["mails_claimed"] == 5, p["mails_claimed"]
    assert p["assign_claimed"] and p["assign_dispatched"], "派遣未完成"
    assert p["signed_in_days"] == 1, "未签到"
    return {"g": g, "obs": obs}


def golden_main_story(env: MockHSREnv) -> dict:
    g = G(env)
    obs = start_game(g)
    obs = g.step(_click_anchor(obs, "main_menu/btn_adventure"))
    obs = settle(g, obs)
    for ch in (1, 2, 3):
        assert env.progress["main_story_chapter"] == ch
        sp = (env.world.story_x, env.world.story_y)
        obs = goto_point(g, obs, sp[0], sp[1], stop=3.0, budget=60)
        obs = settle(g, obs)
        assert "继续任务" in obs.info["available_interactions"], obs.info["available_interactions"]
        obs = g.step(Action.press("f"))
        assert obs.info["screen_id"] == "dialog", obs.info["reason"]
        obs = run_dialog(g, obs)
        obs = settle(g, obs)
        assert obs.info["screen_id"] == "cutscene", obs.info["screen_id"]
        obs = g.step(_click_anchor(obs, "cutscene/btn_skip"))
        assert obs.info["screen_id"] == "battle"
        obs = handle_battle(g, obs)
        obs = settle(g, obs)
        assert obs.info["screen_id"] == "story_complete", obs.info["screen_id"]
        obs = g.step(_click_anchor(obs, "story_complete/btn_continue"))
        obs = settle(g, obs)
        assert obs.info["screen_id"] == "world"
    assert env.progress["main_story_finished"], "主线未完成"
    assert env.progress["main_story_chapter"] == 4
    return {"g": g, "obs": obs}


def golden_chest(env: MockHSREnv) -> dict:
    g = G(env)
    obs = start_game(g)
    obs = g.step(_click_anchor(obs, "main_menu/btn_adventure"))
    obs = settle(g, obs)
    for c in sorted(env.world.chests, key=lambda c: env.world.dist_to(c.x, c.y)):
        if c.opened:
            continue
        obs = open_chest(g, obs, c)
    n = env.progress["chests_opened"]
    assert n >= 10, f"只开了 {n} 个宝箱"
    return {"g": g, "obs": obs}


def golden_farming(env: MockHSREnv) -> dict:
    g = G(env)
    obs = start_game(g)
    obs = g.step(_click_anchor(obs, "main_menu/btn_adventure"))
    obs = settle(g, obs)
    for e in sorted(env.world.enemies, key=lambda e: env.world.dist_to(e.x, e.y)):
        if not e.alive:
            continue
        obs = kill_enemy(g, obs, e)
        obs = settle(g, obs, pred=lambda o: o.info["screen_id"] == "world", max_steps=60)
    for h in sorted(env.world.harvests, key=lambda h: env.world.dist_to(h.x, h.y)):
        if h.taken:
            continue
        obs = take_harvest(g, obs, h)
    for c in sorted(env.world.chests, key=lambda c: env.world.dist_to(c.x, c.y))[:4]:
        if not c.opened:
            obs = open_chest(g, obs, c)
    p = env.progress
    assert p["enemies_killed"] >= 6, f"只击杀 {p['enemies_killed']}"
    assert p["harvests_taken"] >= 8, f"只采集 {p['harvests_taken']}"
    return {"g": g, "obs": obs}


def golden_stress(env: MockHSREnv) -> dict:
    g = G(env)
    obs = start_game(g)
    obs = do_sign_in(g, obs)
    obs = g.step(Action.press("esc"))
    obs = settle(g, obs)
    obs = g.step(_click_anchor(obs, "main_menu/btn_adventure"))
    obs = settle(g, obs)
    c = min((c for c in env.world.chests if not c.opened),
            key=lambda c: env.world.dist_to(c.x, c.y))
    obs = open_chest(g, obs, c)
    p = env.progress
    assert p["signed_in_days"] >= 1 and p["chests_opened"] >= 1
    assert g.popups >= 1 or g.net_errors >= 1, "stress 场景未注入任何异常叠加层"
    return {"g": g, "obs": obs}


GOLDEN = {
    "sandbox": golden_sandbox,
    "daily": golden_daily,
    "main_story": golden_main_story,
    "chest": golden_chest,
    "farming": golden_farming,
    "stress": golden_stress,
}


# --------------------------------------------------------------------------- #
# 自检项
# --------------------------------------------------------------------------- #
def check_render_all_screens() -> str:
    PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    for (w, h) in ((1920, 1080), (1280, 720), (2560, 1440)):
        env = MockHSREnv(seed=0, width=w, height=h)
        env.reset()
        for screen in SCREEN_IDS:
            _prepare_screen(env, screen)
            frame = env.render()
            assert frame.shape == (h, w, 3), f"{screen}@{w}x{h} shape={frame.shape}"
            assert frame.dtype == np.uint8
            assert frame.max() > 10, f"{screen} 帧全黑"
            if (w, h) == (1920, 1080):
                cv2.imwrite(str(PREVIEW_DIR / f"{screen}.png"), frame)
    return f"{len(SCREEN_IDS)} 界面 x 3 分辨率渲染通过，预览已存 {PREVIEW_DIR}"


def check_chinese_text() -> str:
    PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    env = MockHSREnv(seed=0)
    env.reset()
    _prepare_screen(env, "dialog")
    frame = env.render()
    cv2.imwrite(str(PREVIEW_DIR / "dialog.png"), frame)
    inst = [a for a in env.layout if a.template_id == "mock/dialog/text_speaker"][0]
    r = inst.rect
    crop = frame[max(0, r.y - 10):r.y2 + 10, max(0, r.x - 20):r.x2 + 20]
    bright = int((crop.max(axis=2) > 150).sum())
    assert bright > 100, f"说话人区域亮像素仅 {bright}"
    # 正文区域也应有大量文本像素
    box = [a for a in env.layout if a.template_id == "mock/dialog/box_main"][0].rect
    body = frame[box.y:box.y2, box.x:box.x2]
    body_bright = int((body.max(axis=2) > 150).sum())
    assert body_bright > 2000, f"对话框正文亮像素仅 {body_bright}"
    return f"中文渲染验证通过（说话人区域亮像素 {bright}，正文 {body_bright}）"


def check_minimap_heading() -> str:
    """小地图几何双约定：north-up（真实游戏）点角=绝对方位、扇形=heading；
    heading-up（对照）点角=相对方位、扇形固定朝上。Navigator 在线判别后统一换算相对方位。
    """
    msgs = []
    for north in (True, False):
        env = MockHSREnv(seed=5, scenario="farming", minimap_north_up=north)
        env.reset()
        env.force_screen("world")
        w = env.world
        # 清空所有会污染像素质心的标记，只留一个已知位置的参照点（正东 12m）
        # 用**敌人红点**当参照物：它的 BGR(70,70,235) 在小地图里独一份。
        assert w.enemies, "farming 场景里应当至少有一个敌人"
        foe = w.enemies[0]
        w.chests.clear()
        w.harvests.clear()
        w.npcs.clear()
        w.warps.clear()
        w.enemies.clear()
        w.enemies.append(foe)
        foe.alive = True
        foe.x, foe.y = w.px + 12.0, w.py   # 正东 12m
        env.progress["main_story_finished"] = True   # 关掉青色主线标记，避免干扰
        for heading in (0, 90, 180, 270, 45):
            w.heading = float(heading)
            img = env.render()
            roi = img[30:290, 30:290]
            b, g_, r = roi[:, :, 0].astype(int), roi[:, :, 1].astype(int), roi[:, :, 2].astype(int)
            # 1) 实体点角度：north-up=绝对方位；heading-up=相对方位
            dot = (r > 180) & (g_ < 120) & (b < 120)   # 敌人红点 BGR(70,70,235)
            ys, xs = np.nonzero(dot)
            assert len(xs) > 20, f"north={north} heading={heading} 敌人红点像素过少: {len(xs)}"
            ang = math.degrees(math.atan2(xs.mean() - 130, -(ys.mean() - 130))) % 360
            abs_b = w.bearing_to(foe.x, foe.y)
            want = abs_b % 360 if north else (abs_b - heading) % 360
            err = abs((ang - want + 180) % 360 - 180)
            assert err < 12, f"north={north} heading={heading} 标记角={ang:.1f} 期望={want:.1f} 误差={err:.1f}"
            # 2) 朝向扇形：north-up 随 heading 转；heading-up 固定朝上
            sec = (r > 130) & (g_ > 140) & (b < 130) & (r - b > 30)
            ys2, xs2 = np.nonzero(sec)
            assert len(xs2) > 500, f"north={north} heading={heading} 扇形像素过少: {len(xs2)}"
            ang2 = math.degrees(math.atan2(xs2.mean() - 130, -(ys2.mean() - 130))) % 360
            want2 = float(heading) if north else 0.0
            err2 = abs((ang2 - want2 + 180) % 360 - 180)
            assert err2 < 15, f"north={north} heading={heading} 扇形质心角={ang2:.1f} 期望={want2:.1f}"
            msgs.append(f"{'N' if north else 'H'}{heading}°:点{ang:.0f}/期望{want:.0f}(Δ{err:.1f}) 扇形{ang2:.0f}")
    return "小地图朝向几何(双约定): " + " ".join(msgs)


def check_movement() -> str:
    env = MockHSREnv(seed=3, scenario="sandbox")
    env.reset()
    env.force_screen("world")
    w = env.world
    w.enemies.clear()
    w.px, w.py, w.heading = 120.0, 120.0, 30.0
    obs = env.step(Action.hold_move(["w"], 1.0))
    ew = obs.info["world"]
    exp_x = 120 + 6.0 * math.sin(math.radians(30))
    exp_y = 120 + 6.0 * math.cos(math.radians(30))
    err = math.hypot(ew["px"] - exp_x, ew["py"] - exp_y)
    assert err < 0.5, f"前进位移误差 {err:.3f}m"
    assert abs(ew["heading"] - 30.0) < 1e-6, "heading 不应改变"
    # strafe：左平移不改朝向
    w.heading = 0.0
    x0 = w.px
    obs = env.step(Action.hold_move(["a"], 1.0))
    ew = obs.info["world"]
    assert abs((x0 - ew["px"]) - 6.0) < 0.5, f"左平移位移 {x0 - ew['px']:.3f}"
    assert abs(ew["heading"]) < 1e-6
    # 转视角
    obs = env.step(Action.turn(dx=100))
    assert abs(obs.info["world"]["heading"] - 16.0) < 1e-6, obs.info["world"]["heading"]
    return f"移动/平移/转视角语义通过（位移误差 {err:.3f}m）"


def check_anchor_hits() -> str:
    env = MockHSREnv(seed=0)
    env.reset()
    n_checked = 0
    for screen in SCREEN_IDS:
        if screen == "unknown":
            continue
        _prepare_screen(env, screen)
        if screen == "dialog":  # 用无选项节点，使空白/对话框点击合法推进
            env.force_screen("dialog", dialog_id="story_ch1", node_id="c1_n1")
        tids = [a.template_id for a in env.layout]
        for tid in tids:
            _prepare_screen(env, screen)
            if screen == "dialog":
                env.force_screen("dialog", dialog_id="story_ch1", node_id="c1_n1")
            inst = next((a for a in env.layout if a.template_id == tid), None)
            if inst is None or not inst.enabled:
                continue
            obs_before = env.screen_id
            obs = env.step(Action.click(inst.rect.cx, inst.rect.cy))
            reason = obs.info["reason"]
            assert "无效动作" not in reason, \
                f"{screen}/{tid} 点击被判无效: {reason}（原界面 {obs_before}）"
            n_checked += 1
    # 有选项的对话节点：选项锚点必须能推进
    env.force_screen("dialog", dialog_id="story_ch1", node_id="c1_n2")
    inst = next(a for a in env.layout if a.template_id.endswith("btn_option1"))
    obs = env.step(Action.click(inst.rect.cx, inst.rect.cy))
    assert "无效动作" not in obs.info["reason"]
    assert obs.info["screen_id"] == "dialog"
    return f"锚点命中自检通过（{n_checked} 个锚点点击均有效）"


def check_determinism() -> str:
    actions = [Action.click(960, 665), Action.wait_for(0.3), Action.wait_for(0.3), Action.wait_for(0.3),
               Action.wait_for(0.3), Action.wait_for(0.3), Action.wait_for(0.3), Action.wait_for(0.3),
               Action.wait_for(0.3), Action.click(960, 920), Action.turn(dx=137),
               Action.hold_move(["w"], 1.0), Action.press("f"), Action.noop()]
    frames = []
    for _ in range(2):
        env = MockHSREnv(seed=42, scenario="farming")
        env.reset()
        fs = [env.render().copy()]
        for a in actions:
            fs.append(env.step(a).frame.copy())
        frames.append(fs)
    for i, (f1, f2) in enumerate(zip(*frames)):
        assert np.array_equal(f1, f2), f"第 {i} 帧不一致（确定性被破坏）"
    return f"确定性通过（{len(frames[0])} 帧逐像素一致）"


def check_performance() -> str:
    env = MockHSREnv(seed=0, width=1920, height=1080, scenario="farming")
    env.reset()
    results = {}
    for screen in ("world", "battle", "dialog", "main_menu", "map"):
        _prepare_screen(env, screen)
        env.render()
        t0 = time.perf_counter()
        n = 30
        for _ in range(n):
            env.render()
        ms = (time.perf_counter() - t0) / n * 1000
        results[screen] = ms
        assert ms < 25, f"{screen} 渲染 {ms:.1f}ms 超过 25ms"
    msg = " ".join(f"{k}={v:.1f}ms" for k, v in results.items())
    return f"渲染性能通过: {msg}"


def check_golden_paths() -> str:
    lines = []
    for name, fn in GOLDEN.items():
        env = MockHSREnv(seed=123, scenario=name)
        t0 = time.perf_counter()
        out = fn(env)
        wall = time.perf_counter() - t0
        g: G = out["g"]
        p = env.progress
        keyp = {k: p[k] for k in ("chests_opened", "enemies_killed", "harvests_taken",
                                  "daily_training_points", "daily_reward_claimed",
                                  "mails_claimed", "assign_claimed", "assign_dispatched",
                                  "signed_in_days", "main_story_chapter",
                                  "main_story_finished", "farm_runs", "stamina_spent")}
        lines.append(f"  [{name}] steps={env.step_index} reward={g.reward:+.1f} "
                     f"popups={g.popups} net_err={g.net_errors} wall={wall:.1f}s progress={keyp}")
    return "黄金路径全部通关:\n" + "\n".join(lines)


def check_multi_resolution_actions() -> str:
    """在 2560x1440 下用逻辑坐标点击锚点，验证命中测试与分辨率无关。"""
    env = MockHSREnv(seed=0, width=2560, height=1440)
    obs = env.reset()
    assert obs.frame.shape == (1440, 2560, 3)
    inst = next(a for a in env.layout if a.template_id == "mock/login/btn_start")
    obs = env.step(Action.click(inst.rect.cx, inst.rect.cy))  # 逻辑坐标
    assert obs.info["screen_id"] == "loading", obs.info["reason"]
    return "非 1080p 分辨率下逻辑坐标命中通过（2560x1440）"


CHECKS = [
    ("渲染全部界面(3 分辨率)", check_render_all_screens),
    ("中文文本渲染", check_chinese_text),
    ("小地图朝向几何", check_minimap_heading),
    ("移动/转向语义", check_movement),
    ("锚点命中", check_anchor_hits),
    ("确定性", check_determinism),
    ("多分辨率动作", check_multi_resolution_actions),
    ("渲染性能", check_performance),
    ("黄金路径", check_golden_paths),
]


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print("=" * 78)
    print("MockHSR 环境自检 (python -m mockgame.selftest)")
    print("=" * 78)
    failures = 0
    for name, fn in CHECKS:
        t0 = time.perf_counter()
        try:
            msg = fn()
            print(f"[PASS] {name} ({time.perf_counter() - t0:.1f}s)")
            for line in str(msg).splitlines():
                print("       " + line)
        except Exception:
            failures += 1
            print(f"[FAIL] {name} ({time.perf_counter() - t0:.1f}s)")
            traceback.print_exc()
    print("=" * 78)
    if failures:
        print(f"自检失败：{failures} 项未通过")
        return 1
    print("自检全部通过 ✔")
    return 0


if __name__ == "__main__":
    sys.exit(main())
