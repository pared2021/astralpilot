"""UI 界面渲染器：login/loading/main_menu/dialog/cutscene/battle/菜单类/弹窗类。

每个界面都拥有独特稳定的视觉锚点，位置取自 env.layout_rect(template_id)。
"""

from __future__ import annotations

import math

import cv2
import numpy as np

from mockgame.draw import (LOGICAL_H, LOGICAL_W, button, fill_alpha, gradient_bg, hbar,
                           item_cell, panel, put_text, rect_border, rounded_rect, star_field,
                           text_size, wrap_text)
from mockgame import renderer_world as rw


def _r(env, tid: str):
    return env.layout_rect(tid)


def _tids(env, prefix: str) -> list:
    return [a.template_id for a in env.layout if a.template_id.startswith(prefix)]


# --------------------------------------------------------------------------- #
# 背景
# --------------------------------------------------------------------------- #
def _dark_bg(img: np.ndarray, env, seed: int) -> None:
    gradient_bg(img, (28, 18, 12), (58, 40, 30))
    rng = np.random.default_rng(seed)
    pts = rng.integers(0, 255, (140, 2), dtype=int)
    for x, y in pts:
        cv2.circle(img, (int(x * LOGICAL_W / 255), int(y * LOGICAL_H / 255)), 1, (160, 150, 130), -1)


def _world_bg(img: np.ndarray, env, dim: float = 0.0) -> None:
    rw.render_world_view(img, env, env.get_terrain(), dim=dim)


# --------------------------------------------------------------------------- #
# login / loading
# --------------------------------------------------------------------------- #
def render_login(img: np.ndarray, env, texts: list) -> None:
    gradient_bg(img, (46, 24, 14), (16, 10, 24))
    star_field(img, np.random.default_rng(7), 220)
    r = _r(env, "mock/login/title")
    put_text(img, "星穹铁道", r.x + r.w // 2, r.y, 96, (240, 214, 160), align="center", record=texts, shadow=True)
    put_text(img, "HONKAI : STAR RAIL — MOCK", LOGICAL_W // 2, r.y + r.h + 12, 26,
             (170, 160, 150), align="center", record=texts)
    r = _r(env, "mock/login/btn_start")
    button(img, r.x, r.y, r.w, r.h, "开始游戏", texts, enabled=True, highlight=True, font=36)
    r = _r(env, "mock/login/text_ver")
    put_text(img, "v3.7.0-mock", r.x, r.y, 22, (140, 140, 150), record=texts)


def render_loading(img: np.ndarray, env, texts: list) -> None:
    gradient_bg(img, (24, 16, 12), (40, 28, 22))
    frac = env.loading_progress()
    r = _r(env, "mock/loading/icon_spinner")
    cx, cy = r.x + r.w // 2, r.y + r.h // 2
    ang = (env.elapsed * 240.0) % 360.0
    cv2.circle(img, (cx, cy), r.w // 2 - 6, (70, 66, 60), 6)
    cv2.ellipse(img, (cx, cy), (r.w // 2 - 6, r.w // 2 - 6), ang, 0, 100, (230, 200, 120), 6)
    r = _r(env, "mock/loading/bar_progress")
    hbar(img, r.x, r.y, r.w, r.h, frac, (110, 190, 235))
    put_text(img, f"{int(frac * 100)}%", r.x + r.w // 2, r.y - 34, 24, (220, 220, 220),
             align="center", record=texts)
    r = _r(env, "mock/loading/text_tip")
    put_text(img, "正在加载地图资源…", r.x + r.w // 2, r.y, 24, (180, 175, 165),
             align="center", record=texts)


# --------------------------------------------------------------------------- #
# main_menu
# --------------------------------------------------------------------------- #
def render_main_menu(img: np.ndarray, env, texts: list) -> None:
    _world_bg(img, env, dim=0.55)
    fill_alpha(img, 0, 0, LOGICAL_W, LOGICAL_H, (20, 14, 10), 0.25)
    put_text(img, "星穹铁道", LOGICAL_W // 2, 120, 64, (240, 220, 170), align="center",
             record=texts, shadow=True)
    r = _r(env, "mock/main_menu/icon_minimap")
    rw.render_minimap(img, env, r.x + r.w // 2, r.y + r.h // 2, min(r.w, r.h) // 2 - 6)
    r = _r(env, "mock/main_menu/btn_phone")
    button(img, r.x, r.y, r.w, r.h, "手机", texts, highlight=True)
    r = _r(env, "mock/main_menu/btn_map")
    button(img, r.x, r.y, r.w, r.h, "地图", texts)
    r = _r(env, "mock/main_menu/btn_adventure")
    button(img, r.x, r.y, r.w, r.h, "开始探索", texts, highlight=True, font=32)
    r = _r(env, "mock/main_menu/btn_farm")
    button(img, r.x, r.y, r.w, r.h, "副本挑战", texts)
    r = _r(env, "mock/main_menu/text_tracker")
    ch = env.progress["main_story_chapter"]
    fin = env.progress["main_story_finished"]
    label = "主线已全部完成" if fin else f"进行中：第{ch}章"
    fill_alpha(img, r.x - 10, r.y - 6, r.w + 20, r.h + 12, (0, 0, 0), 0.45)
    put_text(img, label, r.x, r.y + 8, 26, (250, 215, 120), record=texts)
    r = _r(env, "mock/main_menu/bar_hint")
    fill_alpha(img, r.x, r.y, r.w, r.h, (0, 0, 0), 0.5)
    put_text(img, "W移动  F交互  M地图  ESC菜单", r.x + r.w // 2, r.y + 10, 24,
             (210, 210, 210), align="center", record=texts)


# --------------------------------------------------------------------------- #
# world（含 interact_prompt 叠加）
# --------------------------------------------------------------------------- #
def render_world(img: np.ndarray, env, texts: list) -> None:
    _world_bg(img, env)
    # 开箱动画：中央金色光环
    if env.chest_anim_progress() is not None:
        p = env.chest_anim_progress()
        cv2.circle(img, (LOGICAL_W // 2, LOGICAL_H // 2), 40 + int(60 * p), (60, 200, 255), 4)
        put_text(img, "开启中…", LOGICAL_W // 2, LOGICAL_H // 2 - 140, 28, (250, 230, 150),
                 align="center", record=texts)
    r = _r(env, "mock/world/icon_minimap")
    rw.render_minimap(img, env, r.x + r.w // 2, r.y + r.h // 2, min(r.w, r.h) // 2 - 8)
    r = _r(env, "mock/world/bar_compass")
    rw.render_compass(img, env.world.heading, texts)
    r = _r(env, "mock/world/btn_phone")
    button(img, r.x, r.y, r.w, r.h, "手机", texts, font=22)
    r = _r(env, "mock/world/btn_map")
    button(img, r.x, r.y, r.w, r.h, "地图", texts, font=22)
    r = _r(env, "mock/world/bar_hotkey")
    rw.render_hotkey_bar(img, r, texts)
    # 交互提示（interact_prompt 激活时）
    act = [a for a in env.layout if a.template_id == "mock/interact_prompt/btn_action"]
    if act:
        rw.render_interact_prompt(img, act[0].text, act[0].rect, texts)
    # 右上坐标调试文本（供视觉校验，OCR 可读到）
    w = env.world
    put_text(img, f"({w.px:.1f}, {w.py:.1f})", 1450, 90, 20, (200, 200, 200), record=texts)


# --------------------------------------------------------------------------- #
# dialog / cutscene
# --------------------------------------------------------------------------- #
def render_dialog(img: np.ndarray, env, texts: list) -> None:
    _world_bg(img, env, dim=0.35)
    node = env.dialog_node
    if node is None:
        return
    r = _r(env, "mock/dialog/box_main")
    fill_alpha(img, r.x, r.y, r.w, r.h, (14, 12, 16), 0.92)
    rect_border(img, r.x, r.y, r.w, r.h, (150, 138, 108), 3)
    rs = _r(env, "mock/dialog/text_speaker")
    fill_alpha(img, rs.x - 12, rs.y - 6, 340, rs.h + 12, (30, 24, 40), 0.95)
    rect_border(img, rs.x - 12, rs.y - 6, 340, rs.h + 12, (190, 170, 120), 2)
    put_text(img, node.speaker, rs.x, rs.y + 6, 32, (250, 225, 160), record=texts)
    for i, line in enumerate(wrap_text(node.text, 34)):
        put_text(img, line, r.x + 40, r.y + 40 + i * 44, 30, (235, 232, 225), record=texts)
    put_text(img, "▼", r.x + r.w - 60, r.y + r.h - 48, 26, (200, 180, 120), record=texts)
    for i in range(3):
        tid = f"mock/dialog/btn_option{i + 1}"
        inst = [a for a in env.layout if a.template_id == tid]
        if not inst:
            continue
        a = inst[0]
        button(img, a.rect.x, a.rect.y, a.rect.w, a.rect.h, a.text, texts, font=26)
    r = _r(env, "mock/dialog/btn_auto")
    button(img, r.x, r.y, r.w, r.h, "自动", texts, enabled=not env.dialog_auto, highlight=env.dialog_auto, font=22)
    r = _r(env, "mock/dialog/btn_speed")
    button(img, r.x, r.y, r.w, r.h, "加速", texts, enabled=not env.dialog_fast, highlight=env.dialog_fast, font=22)


def render_cutscene(img: np.ndarray, env, texts: list) -> None:
    _world_bg(img, env, dim=0.15)
    rt = _r(env, "mock/cutscene/bar_black_top")
    img[rt.y:rt.y + rt.h, :] = 0
    rb = _r(env, "mock/cutscene/bar_black_bottom")
    img[rb.y:rb.y + rb.h, :] = 0
    frac = env.cutscene_progress()
    cap = env.cutscene_caption
    for i, line in enumerate(wrap_text(cap, 40)):
        put_text(img, line, LOGICAL_W // 2, 780 + i * 40, 30, (240, 240, 240),
                 align="center", record=texts, shadow=True)
    hbar(img, 760, 930, 400, 10, frac, (180, 180, 180))
    r = _r(env, "mock/cutscene/btn_skip")
    button(img, r.x, r.y, r.w, r.h, "跳过", texts, font=24)


# --------------------------------------------------------------------------- #
# battle / battle_victory
# --------------------------------------------------------------------------- #
_BATTLE_BG = (36, 26, 30)


def render_battle(img: np.ndarray, env, texts: list) -> None:
    gradient_bg(img, (40, 24, 22), (22, 14, 18))
    b = env.battle or {}
    # 地面
    cv2.ellipse(img, (LOGICAL_W // 2, 720), (700, 160), 0, 0, 360, (52, 40, 38), -1)
    # 敌人（程序化魔物：多边形身体 + 眼睛）
    ex, ey = LOGICAL_W // 2, 480
    lvl = int(b.get("level", 40))
    col = (70, 60, 160) if lvl < 45 else (60, 90, 170)
    pts = []
    for i in range(9):
        a = 2 * math.pi * i / 9 - math.pi / 2
        rr = 110 + (25 if i % 2 else 0)
        pts.append([int(ex + rr * math.cos(a)), int(ey + rr * 0.9 * math.sin(a))])
    cv2.fillPoly(img, [np.array(pts)], col)
    cv2.polylines(img, [np.array(pts)], True, (140, 130, 220), 3)
    cv2.circle(img, (ex - 36, ey - 20), 14, (60, 220, 255), -1)
    cv2.circle(img, (ex + 36, ey - 20), 14, (60, 220, 255), -1)
    cv2.circle(img, (ex - 36, ey - 20), 6, (20, 20, 40), -1)
    cv2.circle(img, (ex + 36, ey - 20), 6, (20, 20, 40), -1)
    # 敌人血条
    r = _r(env, "mock/battle/bar_enemy_hp")
    hp_frac = b.get("hp_frac", 1.0)
    put_text(img, f"虚卒·掠夺者 Lv.{lvl}", r.x + r.w // 2, r.y - 34, 24, (230, 220, 220),
             align="center", record=texts)
    hbar(img, r.x, r.y, r.w, r.h, hp_frac, (70, 70, 220))
    # 回合数
    r = _r(env, "mock/battle/text_round")
    put_text(img, f"回合 {b.get('round', 1)}", r.x, r.y, 30, (240, 235, 220), record=texts)
    # 自动战斗开关
    r = _r(env, "mock/battle/btn_auto")
    auto = bool(b.get("auto"))
    button(img, r.x, r.y, r.w, r.h, "自动战斗", texts, enabled=not auto, highlight=auto, font=24)
    if auto:
        cv2.circle(img, (r.x + r.w - 16, r.y + 14), 6, (80, 230, 120), -1)
    # 四个技能
    glyphs = ["circle", "diamond", "star", "tri"]
    colors = [(90, 190, 240), (120, 220, 140), (80, 200, 255), (200, 140, 240)]
    for i in range(4):
        r = _r(env, f"mock/battle/skill{i + 1}")
        item_cell(img, r.x, r.y, min(r.w, r.h), colors[i], glyphs[i], texts=texts)
    # 我方队伍血条（左下）
    for i in range(4):
        y = 760 + i * 40
        put_text(img, ["开拓者", "三月七", "丹恒", "姬子"][i], 60, y, 20, (220, 220, 220), record=texts)
        hbar(img, 170, y + 2, 220, 14, b.get("team_hp", [1.0] * 4)[i], (90, 200, 120))


def render_battle_victory(img: np.ndarray, env, texts: list) -> None:
    gradient_bg(img, (58, 44, 20), (20, 14, 10))
    star_field(img, np.random.default_rng(3), 120)
    r = _r(env, "mock/battle_victory/title")
    put_text(img, "战斗胜利", r.x + r.w // 2, r.y, 88, (250, 225, 150), align="center",
             record=texts, shadow=True)
    glyphs = ["circle", "diamond", "hex"]
    colors = [(80, 200, 255), (140, 220, 120), (220, 180, 90)]
    for i in range(3):
        r = _r(env, f"mock/battle_victory/item{i + 1}")
        item_cell(img, r.x, r.y, min(r.w, r.h), colors[i], glyphs[i],
                  ["信用点x2000", "古老梦华", "凝滞辉石"][i], texts)
    r = _r(env, "mock/battle_victory/text_continue")
    blink = int(env.elapsed * 2) % 2 == 0
    if blink:
        put_text(img, "点击空白处继续", r.x + r.w // 2, r.y, 30, (235, 235, 235),
                 align="center", record=texts)


# --------------------------------------------------------------------------- #
# phone_menu
# --------------------------------------------------------------------------- #
def render_phone_menu(img: np.ndarray, env, texts: list) -> None:
    _world_bg(img, env, dim=0.6)
    r = _r(env, "mock/phone_menu/panel")
    fill_alpha(img, r.x, r.y, r.w, r.h, (18, 16, 24), 0.94)
    rect_border(img, r.x, r.y, r.w, r.h, (160, 150, 110), 3)
    put_text(img, "手机", r.x + r.w // 2, r.y + 20, 34, (240, 220, 170), align="center", record=texts)
    icons = [("icon_daily", "每日实训", "star", (80, 200, 255)),
             ("icon_mail", "邮件", "square", (120, 220, 150)),
             ("icon_assign", "派遣", "diamond", (220, 180, 100)),
             ("icon_sign", "签到", "circle", (240, 130, 130)),
             ("icon_map", "地图", "hex", (140, 200, 240)),
             ("icon_shop", "商城", "tri", (210, 150, 240))]
    for tid, name, glyph, col in icons:
        r = _r(env, f"mock/phone_menu/{tid}")
        item_cell(img, r.x, r.y, min(r.w, r.h), col, glyph, name, texts)


# --------------------------------------------------------------------------- #
# daily_training / daily_reward
# --------------------------------------------------------------------------- #
def render_daily_training(img: np.ndarray, env, texts: list) -> None:
    gradient_bg(img, (30, 24, 20), (18, 14, 16))
    panel(img, 100, 40, 1720, 940, "每日实训", texts)
    pts = env.progress["daily_training_points"]
    r = _r(env, "mock/daily_training/bar_activity")
    put_text(img, "活跃度", r.x - 4, r.y - 34, 22, (210, 205, 190), record=texts)
    hbar(img, r.x, r.y, r.w, r.h, pts / 500.0, (100, 200, 240))
    r = _r(env, "mock/daily_training/text_points")
    put_text(img, f"{pts}/500", r.x, r.y, 28, (250, 225, 150), record=texts)
    for i, task in enumerate(env.daily_tasks, 1):
        rc = _r(env, f"mock/daily_training/check_task{i}")
        rt = _r(env, f"mock/daily_training/text_task{i}")
        rb = _r(env, f"mock/daily_training/btn_goto{i}")
        cv2.rectangle(img, (rc.x, rc.y), (rc.x + rc.w, rc.y + rc.h), (70, 68, 64), -1)
        cv2.rectangle(img, (rc.x, rc.y), (rc.x + rc.w, rc.y + rc.h), (150, 145, 130), 2)
        if task["done"]:
            cv2.line(img, (rc.x + 8, rc.y + rc.h // 2), (rc.x + rc.w // 2 - 2, rc.y + rc.h - 10), (80, 220, 120), 4)
            cv2.line(img, (rc.x + rc.w // 2 - 2, rc.y + rc.h - 10), (rc.x + rc.w - 8, rc.y + 8), (80, 220, 120), 4)
        col = (160, 158, 150) if task["done"] else (235, 232, 225)
        put_text(img, task["name"], rt.x, rt.y + 8, 28, col, record=texts)
        put_text(img, "+100", rt.x + rt.w - 90, rt.y + 12, 22, (190, 180, 120), record=texts)
        button(img, rb.x, rb.y, rb.w, rb.h, "已完成" if task["done"] else "前往",
               texts, enabled=not task["done"], font=24)
    r = _r(env, "mock/daily_training/btn_claim")
    can = env.progress["daily_training_points"] >= 500 and not env.progress["daily_reward_claimed"]
    label = "已领取" if env.progress["daily_reward_claimed"] else "领取奖励"
    button(img, r.x, r.y, r.w, r.h, label, texts, enabled=can, highlight=can, font=30)
    r = _r(env, "mock/daily_training/btn_back")
    button(img, r.x, r.y, r.w, r.h, "返回", texts, font=24)


def render_daily_reward(img: np.ndarray, env, texts: list) -> None:
    gradient_bg(img, (40, 32, 20), (18, 14, 12))
    panel(img, 460, 140, 1000, 800, "实训奖励", texts)
    glyphs = ["star", "circle", "diamond", "hex"]
    colors = [(70, 210, 255), (130, 220, 120), (230, 190, 90), (200, 140, 230)]
    names = ["星琼x60", "信用点x3000", "旅情见闻", "稀薄以太"]
    for i in range(4):
        r = _r(env, f"mock/daily_reward/item{i + 1}")
        item_cell(img, r.x, r.y, min(r.w, r.h), colors[i], glyphs[i], names[i], texts)
    r = _r(env, "mock/daily_reward/btn_confirm")
    button(img, r.x, r.y, r.w, r.h, "确认", texts, highlight=True, font=30)


# --------------------------------------------------------------------------- #
# mail / assign / sign_in
# --------------------------------------------------------------------------- #
def render_mail(img: np.ndarray, env, texts: list) -> None:
    gradient_bg(img, (26, 22, 24), (16, 14, 18))
    panel(img, 100, 40, 1720, 940, "邮件", texts)
    titles = ["版本更新公告", "补偿发放通知", "列车长帕姆的问候", "活动「星天演算」", "系统维护预告"]
    claimed = env.progress["mails_claimed"] > 0
    for i in range(5):
        r = _r(env, f"mock/mail/list_item{i + 1}")
        fill_alpha(img, r.x, r.y, r.w, r.h, (44, 40, 46), 0.9)
        rect_border(img, r.x, r.y, r.w, r.h, (110, 104, 92), 1)
        unread = not claimed and i < 3
        if unread:
            cv2.circle(img, (r.x + 24, r.y + r.h // 2), 8, (60, 60, 230), -1)
        put_text(img, titles[i - 1], r.x + 48, r.y + 16, 26,
                 (240, 238, 230) if unread else (170, 168, 162), record=texts)
        put_text(img, "帕姆" if i % 2 else "系统", r.x + 48, r.y + 58, 20, (150, 148, 142), record=texts)
    r = _r(env, "mock/mail/text_content")
    fill_alpha(img, r.x, r.y, r.w, r.h, (36, 33, 40), 0.9)
    rect_border(img, r.x, r.y, r.w, r.h, (110, 104, 92), 1)
    body = "亲爱的开拓者：感谢您游玩星穹铁道。附件是本周的补偿与活动奖励，请及时领取。愿您的旅途星光璀璨。——列车组"
    for i, line in enumerate(wrap_text(body, 26)):
        put_text(img, line, r.x + 30, r.y + 30 + i * 40, 26, (230, 228, 222), record=texts)
    r = _r(env, "mock/mail/btn_claim_all")
    button(img, r.x, r.y, r.w, r.h, "已领取" if claimed else "一键领取", texts,
           enabled=not claimed, highlight=not claimed, font=28)
    r = _r(env, "mock/mail/btn_back")
    button(img, r.x, r.y, r.w, r.h, "返回", texts, font=24)


def render_assign(img: np.ndarray, env, texts: list) -> None:
    gradient_bg(img, (24, 26, 22), (14, 16, 14))
    panel(img, 100, 40, 1720, 940, "派遣委托", texts)
    claimed = env.progress["assign_claimed"]
    dispatched = env.progress["assign_dispatched"]
    names = ["星际和平公司", "贝洛伯格科研", "仙舟物资运送", "匹诺康尼巡演"]
    for i in range(4):
        r = _r(env, f"mock/assign/slot{i + 1}")
        fill_alpha(img, r.x, r.y, r.w, r.h, (40, 38, 44), 0.92)
        rect_border(img, r.x, r.y, r.w, r.h, (120, 112, 96), 2)
        cv2.circle(img, (r.x + r.w // 2, r.y + 90), 46, (150, 120, 90), -1)
        cv2.rectangle(img, (r.x + r.w // 2 - 40, r.y + 150), (r.x + r.w // 2 + 40, r.y + 230), (110, 130, 160), -1)
        put_text(img, names[i], r.x + r.w // 2, r.y + 246, 22, (230, 228, 220), align="center", record=texts)
        if claimed and not dispatched:
            put_text(img, "空闲", r.x + r.w // 2, r.y + r.h - 50, 24, (170, 170, 170), align="center", record=texts)
        elif dispatched:
            hbar(img, r.x + 40, r.y + r.h - 60, r.w - 80, 18, 0.3 + i * 0.15, (100, 190, 230))
            put_text(img, "派遣中", r.x + r.w // 2, r.y + r.h - 36, 20, (190, 220, 240), align="center", record=texts)
        else:
            put_text(img, "已完成", r.x + r.w // 2, r.y + r.h - 50, 26, (120, 230, 140), align="center", record=texts)
    r = _r(env, "mock/assign/btn_claim_all")
    button(img, r.x, r.y, r.w, r.h, "已领取" if claimed else "一键领取", texts,
           enabled=not claimed, highlight=not claimed, font=28)
    r = _r(env, "mock/assign/btn_dispatch_all")
    button(img, r.x, r.y, r.w, r.h, "已派遣" if dispatched else "一键派遣", texts,
           enabled=claimed and not dispatched, highlight=claimed and not dispatched, font=28)
    r = _r(env, "mock/assign/btn_back")
    button(img, r.x, r.y, r.w, r.h, "返回", texts, font=24)


def render_sign_in(img: np.ndarray, env, texts: list) -> None:
    gradient_bg(img, (30, 22, 26), (16, 12, 16))
    panel(img, 140, 80, 1640, 860, "每日签到", texts)
    days = env.progress["signed_in_days"]
    glyphs = ["circle", "diamond", "star", "circle", "diamond", "star", "hex"]
    for i in range(7):
        r = _r(env, f"mock/sign_in/day{i + 1}")
        got = i < days
        fill_alpha(img, r.x, r.y, r.w, r.h, (60, 52, 40) if got else (40, 38, 44), 0.95)
        rect_border(img, r.x, r.y, r.w, r.h, (210, 180, 100) if i == days else (110, 104, 92),
                    3 if i == days else 1)
        item_cell(img, r.x + 42, r.y + 30, r.w - 84, (230, 190, 90) if got else (150, 150, 160),
                  glyphs[i], texts=texts)
        put_text(img, f"第{i + 1}天", r.x + r.w // 2, r.y + r.h - 46, 20,
                 (230, 226, 216) if got else (170, 168, 162), align="center", record=texts)
        if got:
            put_text(img, "✓", r.x + r.w - 34, r.y + 6, 26, (110, 230, 130), record=texts)
    r = _r(env, "mock/sign_in/btn_sign")
    done = days > 0
    button(img, r.x, r.y, r.w, r.h, "已签到" if done else "签到", texts,
           enabled=not done, highlight=not done, font=30)
    r = _r(env, "mock/sign_in/btn_back")
    button(img, r.x, r.y, r.w, r.h, "返回", texts, font=24)


# --------------------------------------------------------------------------- #
# map
# --------------------------------------------------------------------------- #
def render_map(img: np.ndarray, env, texts: list) -> None:
    terrain = env.get_terrain()
    small = cv2.resize(terrain, (1760, 900), interpolation=cv2.INTER_AREA)
    img[90:990, 80:1840] = small
    fill_alpha(img, 80, 90, 1760, 900, (10, 20, 30), 0.35)
    rect_border(img, 80, 90, 1760, 900, (160, 150, 110), 3)
    r = _r(env, "mock/map/title")
    put_text(img, "雅利洛-VI", r.x, r.y, 44, (240, 225, 170), record=texts, shadow=True)
    w = env.world
    # 玩家位置标记（金色箭头，按世界坐标映射到地图面板）
    mx = int(80 + w.px / w.width * 1760)
    my = int(90 + (1 - w.py / w.height) * 900)
    cv2.circle(img, (mx, my), 9, (60, 200, 255), -1)
    cv2.circle(img, (mx, my), 13, (255, 255, 255), 2)
    n_warps = len(w.warps)
    for i in range(8):
        tid = f"mock/map/warp{i + 1}"
        inst = [a for a in env.layout if a.template_id == tid]
        if not inst:
            continue
        a = inst[0]
        cx0, cy0 = a.rect.x + a.rect.w // 2, a.rect.y + a.rect.h // 2
        selected = env.selected_warp == i
        col = (255, 240, 120) if selected else (200, 200, 60)
        cv2.circle(img, (cx0, cy0), 20 if selected else 14, col, -1)
        cv2.circle(img, (cx0, cy0), 22 if selected else 16, (250, 250, 250), 2)
        if i < n_warps:
            put_text(img, w.warps[i][0], cx0, cy0 + 26, 20, (235, 235, 230), align="center",
                     record=texts, shadow=True)
    r = _r(env, "mock/map/btn_teleport")
    if any(a.template_id == "mock/map/btn_teleport" for a in env.layout):
        button(img, r.x, r.y, r.w, r.h, "传送", texts, highlight=True, font=30)
    r = _r(env, "mock/map/btn_back")
    button(img, r.x, r.y, r.w, r.h, "返回", texts, font=24)


# --------------------------------------------------------------------------- #
# chest_reward / reward_popup / popup / network_error
# --------------------------------------------------------------------------- #
def render_chest_reward(img: np.ndarray, env, texts: list) -> None:
    gradient_bg(img, (44, 34, 18), (18, 14, 10))
    r = _r(env, "mock/chest_reward/icon_chest")
    cx0, cy0 = r.x + r.w // 2, r.y + r.h // 2
    rare = env.pending_chest_tier == "rare"
    body = (90, 150, 210) if rare else (110, 150, 190)
    cv2.rectangle(img, (cx0 - 110, cy0 - 40), (cx0 + 110, cy0 + 90), body, -1)
    cv2.rectangle(img, (cx0 - 110, cy0 - 40), (cx0 + 110, cy0 + 90), (60, 100, 150), 4)
    cv2.ellipse(img, (cx0, cy0 - 40), (110, 55), 0, 180, 360, (130, 175, 225), -1)
    cv2.rectangle(img, (cx0 - 18, cy0 - 60), (cx0 + 18, cy0 + 20), (230, 200, 110), -1)
    cv2.circle(img, (cx0, cy0 + 6), 12, (120, 90, 40), -1)
    put_text(img, "稀有宝箱" if rare else "普通宝箱", cx0, r.y - 46, 30, (250, 225, 150),
             align="center", record=texts, shadow=True)
    glyphs = ["star", "circle", "diamond"]
    colors = [(70, 210, 255), (130, 220, 120), (230, 190, 90)]
    names = ["星琼x5", "信用点x1000", "梦之珠泪"]
    if rare:
        names = ["星琼x20", "遗器残件", "稀薄以太"]
    for i in range(3):
        r = _r(env, f"mock/chest_reward/item{i + 1}")
        item_cell(img, r.x, r.y, min(r.w, r.h), colors[i], glyphs[i], names[i], texts)
    r = _r(env, "mock/chest_reward/btn_close")
    button(img, r.x, r.y, r.w, r.h, "关闭", texts, highlight=True, font=28)


def render_reward_popup(img: np.ndarray, env, texts: list) -> None:
    fill_alpha(img, 0, 0, LOGICAL_W, LOGICAL_H, (0, 0, 0), 0.55)
    panel(img, 560, 220, 800, 640, "获得物品", texts)
    r = _r(env, "mock/reward_popup/icon_item")
    item_cell(img, r.x, r.y, min(r.w, r.h), (230, 190, 90), "star", texts=texts)
    r = _r(env, "mock/reward_popup/text_count")
    name = env.pending_reward_name or "星琼"
    cnt = env.pending_reward_count or 1
    put_text(img, f"{name} x{cnt}", r.x + r.w // 2, r.y, 30, (250, 235, 200), align="center", record=texts)
    r = _r(env, "mock/reward_popup/btn_confirm")
    button(img, r.x, r.y, r.w, r.h, "确认", texts, highlight=True, font=28)


def render_popup(img: np.ndarray, env, texts: list) -> None:
    fill_alpha(img, 0, 0, LOGICAL_W, LOGICAL_H, (0, 0, 0), 0.6)
    r = _r(env, "mock/popup/panel")
    fill_alpha(img, r.x, r.y, r.w, r.h, (34, 30, 40), 0.98)
    rect_border(img, r.x, r.y, r.w, r.h, (200, 180, 120), 3)
    rt = _r(env, "mock/popup/title")
    put_text(img, env.popup_title, rt.x + rt.w // 2, rt.y, 40, (250, 225, 160), align="center", record=texts)
    body = {"活动公告": "全新活动「星穹演算」即将开启，完成挑战可获得限定光锥。",
            "版本更新": "服务器将于凌晨4点进行版本更新维护，预计持续3小时。",
            "签到提醒": "您今日尚未签到，签到可累积获得星琼奖励。"}.get(env.popup_title, "这是一条公告。")
    for i, line in enumerate(wrap_text(body, 24)):
        put_text(img, line, r.x + 80, r.y + 160 + i * 46, 30, (235, 232, 225), record=texts)
    rb = _r(env, "mock/popup/btn_close")
    cv2.circle(img, (rb.x + rb.w // 2, rb.y + rb.h // 2), rb.w // 2, (70, 64, 78), -1)
    cv2.circle(img, (rb.x + rb.w // 2, rb.y + rb.h // 2), rb.w // 2, (200, 190, 160), 2)
    put_text(img, "×", rb.x + rb.w // 2, rb.y + 6, 40, (250, 250, 250), align="center", record=texts)
    btn_txt_r = (820, 700, 280, 72)
    button(img, *btn_txt_r[:2], btn_txt_r[2], btn_txt_r[3], "我知道了", texts, highlight=True, font=28)


def render_network_error(img: np.ndarray, env, texts: list) -> None:
    fill_alpha(img, 0, 0, LOGICAL_W, LOGICAL_H, (0, 0, 0), 0.72)
    r = _r(env, "mock/network_error/panel")
    rounded_rect(img, r.x, r.y, r.w, r.h, (32, 30, 36), radius=16)
    rect_border(img, r.x, r.y, r.w, r.h, (150, 140, 120), 2)
    rt = _r(env, "mock/network_error/text_title")
    put_text(img, "网络连接中断", rt.x + rt.w // 2, rt.y, 44, (240, 235, 230), align="center", record=texts)
    put_text(img, "错误码：-1004  请检查网络后重试", r.x + r.w // 2, rt.y + rt.h + 24, 24,
             (180, 176, 170), align="center", record=texts)
    rb = _r(env, "mock/network_error/btn_reconnect")
    button(img, rb.x, rb.y, rb.w, rb.h, "重新连接", texts, highlight=True, font=30)


# --------------------------------------------------------------------------- #
# esc_menu / stamina_farm / story_complete / unknown
# --------------------------------------------------------------------------- #
def render_esc_menu(img: np.ndarray, env, texts: list) -> None:
    _world_bg(img, env, dim=0.65)
    fill_alpha(img, 120, 180, 560, 720, (22, 20, 26), 0.95)
    rect_border(img, 120, 180, 560, 720, (150, 140, 110), 3)
    for tid, name in (("item_settings", "设置"), ("item_gallery", "图鉴"), ("item_exit", "退出游戏")):
        r = _r(env, f"mock/esc_menu/{tid}")
        fill_alpha(img, r.x, r.y, r.w, r.h, (56, 52, 62), 0.95)
        rect_border(img, r.x, r.y, r.w, r.h, (140, 132, 112), 2)
        put_text(img, name, r.x + 36, r.y + (r.h - 30) // 2, 30, (240, 236, 226), record=texts)
    r = _r(env, "mock/esc_menu/btn_back")
    button(img, r.x, r.y, r.w, r.h, "返回", texts, highlight=True, font=30)
    r = _r(env, "mock/esc_menu/panel_char")
    fill_alpha(img, r.x, r.y, r.w, r.h, (26, 24, 30), 0.95)
    rect_border(img, r.x, r.y, r.w, r.h, (150, 140, 110), 3)
    rc = _r(env, "mock/esc_menu/text_char")
    put_text(img, "开拓者", rc.x, rc.y, 36, (250, 225, 160), record=texts)
    cv2.circle(img, (r.x + r.w // 2, r.y + 320), 130, (90, 80, 100), -1)
    cv2.circle(img, (r.x + r.w // 2, r.y + 250), 60, (200, 180, 160), -1)
    cv2.rectangle(img, (r.x + r.w // 2 - 70, r.y + 320), (r.x + r.w // 2 + 70, r.y + 480), (120, 110, 140), -1)
    put_text(img, "等级 45   世界等级 5   开拓力 240", r.x + r.w // 2, r.y + 560, 26,
             (220, 218, 210), align="center", record=texts)


def render_stamina_farm(img: np.ndarray, env, texts: list) -> None:
    gradient_bg(img, (28, 20, 26), (14, 12, 16))
    panel(img, 120, 100, 1680, 860, "", texts)
    r = _r(env, "mock/stamina_farm/text_dungeon")
    put_text(img, "侵蚀隧洞", r.x, r.y, 52, (245, 225, 170), record=texts)
    r = _r(env, "mock/stamina_farm/text_stamina")
    put_text(img, f"剩余体力：{env.progress['stamina']}", r.x, r.y, 30, (230, 228, 220), record=texts)
    r = _r(env, "mock/stamina_farm/text_count")
    put_text(img, f"挑战次数：{env.progress['farm_runs']}/6", r.x, r.y, 30, (230, 228, 220), record=texts)
    r = _r(env, "mock/stamina_farm/icon_dungeon")
    fill_alpha(img, r.x, r.y, r.w, r.h, (40, 30, 46), 0.95)
    rect_border(img, r.x, r.y, r.w, r.h, (140, 120, 160), 2)
    cv2.circle(img, (r.x + r.w // 2, r.y + r.h // 2), 120, (70, 50, 90), -1)
    for i in range(6):
        a = math.pi * 2 * i / 6 + env.elapsed * 0.5
        px = int(r.x + r.w // 2 + 150 * math.cos(a))
        py = int(r.y + r.h // 2 + 150 * math.sin(a))
        cv2.circle(img, (px, py), 14, (130, 90, 170), -1)
    put_text(img, "推荐队伍等级 Lv.40+", r.x + r.w // 2, r.y + r.h - 50, 22,
             (190, 186, 180), align="center", record=texts)
    r = _r(env, "mock/stamina_farm/btn_challenge")
    can = env.progress["stamina"] >= 30
    button(img, r.x, r.y, r.w, r.h, "挑战（体力30）", texts, enabled=can, highlight=can, font=28)
    r = _r(env, "mock/stamina_farm/btn_back")
    button(img, r.x, r.y, r.w, r.h, "返回", texts, font=24)


def render_story_complete(img: np.ndarray, env, texts: list) -> None:
    gradient_bg(img, (52, 40, 22), (18, 14, 12))
    star_field(img, np.random.default_rng(11), 140)
    r = _r(env, "mock/story_complete/title")
    ch = max(1, env.progress["main_story_chapter"])
    put_text(img, "章节完成", r.x + r.w // 2, r.y, 84, (250, 228, 155), align="center",
             record=texts, shadow=True)
    put_text(img, f"第{ch}章 · 旅途仍在继续", LOGICAL_W // 2, r.y + r.h + 20, 30,
             (235, 225, 200), align="center", record=texts)
    for i, (glyph, col, nm) in enumerate([("star", (70, 210, 255), "星琼x100"),
                                          ("hex", (220, 180, 90), "里程碑勋章")]):
        r = _r(env, f"mock/story_complete/item{i + 1}")
        item_cell(img, r.x, r.y, min(r.w, r.h), col, glyph, nm, texts)
    r = _r(env, "mock/story_complete/btn_continue")
    button(img, r.x, r.y, r.w, r.h, "继续", texts, highlight=True, font=30)


def render_unknown(img: np.ndarray, env, texts: list) -> None:
    variant = env.unknown_variant % 3
    rng = np.random.default_rng(1000 + variant)
    if variant == 0:  # 纯噪声
        img[:] = rng.integers(0, 255, img.shape, dtype=np.uint8)
    elif variant == 1:  # 近黑屏 + 微弱杂点
        img[:] = 6
        for _ in range(80):
            cv2.circle(img, (int(rng.integers(0, LOGICAL_W)), int(rng.integers(0, LOGICAL_H))),
                       1, (40, 40, 40), -1)
    else:  # 伪造"浏览器窗口"
        img[:] = (240, 240, 240)
        cv2.rectangle(img, (60, 40), (1860, 1040), (250, 250, 250), -1)
        cv2.rectangle(img, (60, 40), (1860, 1040), (160, 160, 160), 2)
        cv2.rectangle(img, (60, 40), (1860, 110), (225, 225, 228), -1)
        for i, c in enumerate([(92, 190, 240), (110, 210, 140), (120, 140, 240)]):
            cv2.circle(img, (95 + i * 34, 75), 11, c, -1)
        cv2.rectangle(img, (220, 58), (1500, 94), (255, 255, 255), -1)
        put_text(img, "https://www.example-mock.com/search?q=noise", 240, 62, 20, (90, 90, 90), record=texts)
        cv2.rectangle(img, (100, 150), (900, 210), (230, 232, 235), -1)
        for i in range(12):
            y = 260 + i * 56
            cv2.rectangle(img, (100, y), (1820, y + 16), (215, 218, 222), -1)
            cv2.rectangle(img, (100, y + 26), (1200 + int(rng.integers(0, 500)), y + 38), (228, 230, 233), -1)
        put_text(img, "网页搜索结果 - Mock Browser", 120, 158, 30, (60, 60, 60), record=texts)
