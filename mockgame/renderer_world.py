"""大世界渲染器：程序化地形（缓存平移裁剪）、实体图标、圆形小地图、指南针条。

地形以世界坐标渲染：屏幕中心=玩家位置，12 逻辑像素/米。
小地图：圆心 (160,160)，半径 130，覆盖左上 (30,30)~(290,290)。
"""

from __future__ import annotations

import math

import cv2
import numpy as np

from mockgame.draw import LOGICAL_H, LOGICAL_W, fill_alpha, put_text, rect_border, rounded_rect

TILE = 1440          # 地形 tile 边长（像素），世界按此取模循环
PX_PER_M = 12.0      # 世界视图比例：逻辑像素/米
MAP_CX, MAP_CY, MAP_R = 160, 160, 130
MAP_RANGE_M = 30.0   # 小地图显示半径（米）
COMPASS_X, COMPASS_Y, COMPASS_W, COMPASS_H = 660, 14, 600, 44
COMPASS_PPD = COMPASS_W / 240.0  # 指南针像素/度


def make_terrain(rng: np.random.Generator) -> np.ndarray:
    """预生成 TILE x TILE 的地形 tile（草地/道路/水域/岩石），只生成一次。"""
    yy, xx = np.mgrid[0:TILE, 0:TILE].astype(np.float32)
    # 基础草地：多尺度平滑噪声
    grass = np.zeros((TILE, TILE), np.float32)
    for scale in (24.0, 64.0, 180.0):
        n = rng.standard_normal((int(TILE / scale) + 2, int(TILE / scale) + 2)).astype(np.float32)
        n = cv2.resize(n, (TILE, TILE), interpolation=cv2.INTER_CUBIC)
        grass += n * (scale / 64.0)
    grass = (grass - grass.min()) / (grass.max() - grass.min() + 1e-6)
    img = np.zeros((TILE, TILE, 3), np.uint8)
    lo = np.array([44, 78, 38], np.float32)   # BGR 深草
    hi = np.array([74, 122, 58], np.float32)  # BGR 亮草
    t = grass[:, :, None]
    img[:] = (lo * (1 - t) + hi * t).astype(np.uint8)

    # 道路：两条交叉的横贯带（土黄色）
    road_col = np.array([78, 148, 168], np.uint8)
    band = 46
    for cy, amp, freq in ((TILE * 0.35, 60, 2), (TILE * 0.7, 40, 3)):
        xs = np.arange(TILE)
        cyx = cy + amp * np.sin(2 * np.pi * freq * xs / TILE)
        rows = np.clip((cyx[:, None] + np.arange(-band, band)[None, :]).astype(int), 0, TILE - 1)
        img[rows, xs[:, None]] = road_col
    xs2 = np.arange(TILE)
    cxy = TILE * 0.5 + 50 * np.sin(2 * np.pi * 2 * xs2 / TILE)
    cols = np.clip((cxy[None, :] + np.arange(-band, band)[:, None]).astype(int), 0, TILE - 1)
    img[cols, xs2[None, :]] = road_col

    # 水域：几块椭圆湖（蓝色 + 浅岸）
    for _ in range(3):
        cx = int(rng.uniform(100, TILE - 100))
        cy = int(rng.uniform(100, TILE - 100))
        ax = int(rng.uniform(90, 180))
        ay = int(rng.uniform(60, 140))
        ang = int(rng.uniform(0, 180))
        cv2.ellipse(img, (cx, cy), (ax + 14, ay + 14), ang, 0, 360, (96, 140, 120), -1)
        cv2.ellipse(img, (cx, cy), (ax, ay), ang, 0, 360, (148, 108, 62), -1)

    # 岩石：散布的灰色多边形
    for _ in range(26):
        cx = int(rng.uniform(0, TILE))
        cy = int(rng.uniform(0, TILE))
        r = int(rng.uniform(12, 34))
        pts = []
        for i in range(7):
            a = 2 * math.pi * i / 7 + rng.uniform(-0.3, 0.3)
            rr = r * rng.uniform(0.6, 1.1)
            pts.append([int(cx + rr * math.cos(a)), int(cy + rr * math.sin(a))])
        gray = int(rng.uniform(86, 120))
        cv2.fillPoly(img, [np.array(pts)], (gray, gray, int(gray * 1.05)))
    return img


def _segs(start: int, length: int) -> list[tuple[int, int]]:
    """把 [start, start+length) 按 TILE 取模拆成若干段连续切片（支持 length > TILE）。"""
    segs: list[tuple[int, int]] = []
    pos = start % TILE
    remaining = length
    while remaining > 0:
        take = min(TILE - pos, remaining)
        segs.append((pos, take))
        pos = 0
        remaining -= take
    return segs


def _wrapped_crop(tile: np.ndarray, off_x: int, off_y: int, w: int, h: int) -> np.ndarray:
    """按取模偏移从 tile 循环裁剪 w x h 区域（分段切片拷贝，最快 1 段、最多 4 段）。"""
    out = np.empty((h, w, 3), np.uint8)
    xs, ys = off_x % TILE, off_y % TILE
    col = 0
    for sx, sw in _segs(xs, w):
        row = 0
        for sy, sh in _segs(ys, h):
            out[row:row + sh, col:col + sw] = tile[sy:sy + sh, sx:sx + sw]
            row += sh
        col += sw
    return out


def render_world_view(img: np.ndarray, env, terrain: np.ndarray, dim: float = 0.0) -> None:
    """渲染第一人称俯视大世界背景 + 实体 + 玩家，到逻辑画布 img。"""
    w = env.world
    off_x = int(round(w.px * PX_PER_M)) - LOGICAL_W // 2
    off_y = int(round(-(w.py * PX_PER_M))) + LOGICAL_H // 2  # 北=屏幕上方 => y 取反
    view = _wrapped_crop(terrain, off_x, off_y, LOGICAL_W, LOGICAL_H)
    img[:] = view
    if dim > 0:
        fill_alpha(img, 0, 0, LOGICAL_W, LOGICAL_H, (0, 0, 0), dim)

    cx, cy = LOGICAL_W // 2, LOGICAL_H // 2

    def to_screen(wx: float, wy: float) -> tuple[int, int] | None:
        sx = int(cx + (wx - w.px) * PX_PER_M)
        sy = int(cy - (wy - w.py) * PX_PER_M)
        if -40 <= sx < LOGICAL_W + 40 and -40 <= sy < LOGICAL_H + 40:
            return sx, sy
        return None

    # 传送点（青）
    for name, wx, wy in w.warps:
        p = to_screen(wx, wy)
        if p:
            cv2.circle(img, p, 12, (200, 200, 60), -1)
            cv2.circle(img, p, 12, (255, 255, 160), 2)
    # 宝箱（黄方块）
    for c in w.chests:
        p = to_screen(c.x, c.y)
        if p:
            col = (60, 200, 230) if not c.opened else (90, 90, 90)
            if c.tier == "rare" and not c.opened:
                col = (40, 140, 255)
            cv2.rectangle(img, (p[0] - 10, p[1] - 8), (p[0] + 10, p[1] + 8), col, -1)
            cv2.rectangle(img, (p[0] - 10, p[1] - 8), (p[0] + 10, p[1] + 8), (30, 30, 30), 2)
    # 采集点（绿三角）
    for h in w.harvests:
        p = to_screen(h.x, h.y)
        if p:
            col = (80, 200, 90) if not h.taken else (90, 90, 90)
            cv2.fillPoly(img, [np.array([[p[0], p[1] - 10], [p[0] + 9, p[1] + 7], [p[0] - 9, p[1] + 7]])], col)
    # NPC（蓝）
    for n in w.npcs:
        p = to_screen(n.x, n.y)
        if p:
            cv2.circle(img, (p[0], p[1] - 6), 7, (230, 150, 70), -1)
            cv2.rectangle(img, (p[0] - 6, p[1]), (p[0] + 6, p[1] + 12), (230, 150, 70), -1)
    # 敌人（红）
    for e in w.enemies:
        p = to_screen(e.x, e.y)
        if p and e.alive:
            cv2.circle(img, p, 13, (60, 60, 220), -1)
            cv2.circle(img, p, 13, (120, 120, 255), 2)
            cv2.line(img, (p[0] - 7, p[1] - 7), (p[0] + 7, p[1] + 7), (250, 250, 250), 2)
            cv2.line(img, (p[0] + 7, p[1] - 7), (p[0] - 7, p[1] + 7), (250, 250, 250), 2)
    # 主线任务点（金色星形 + 光柱）
    p = to_screen(w.story_x, w.story_y)
    if p:
        ch = env.progress.get("main_story_chapter", 1)
        if not env.progress.get("main_story_finished") or ch <= 3:
            cv2.rectangle(img, (p[0] - 3, p[1] - 90), (p[0] + 3, p[1]), (60, 190, 255), -1)
            pts = []
            for i in range(10):
                a = math.pi / 2 + i * math.pi / 5
                rr = 16 if i % 2 == 0 else 7
                pts.append([int(p[0] + rr * math.cos(a)), int(p[1] - 90 - rr * math.sin(a))])
            cv2.fillPoly(img, [np.array(pts)], (60, 200, 255))

    # 玩家角色（中心，带朝向箭头）
    cv2.circle(img, (cx, cy), 14, (240, 240, 245), -1)
    cv2.circle(img, (cx, cy), 14, (60, 60, 60), 2)
    hrad = math.radians(w.heading)
    tip = (int(cx + 26 * math.sin(hrad)), int(cy - 26 * math.cos(hrad)))
    cv2.arrowedLine(img, (cx, cy), tip, (80, 220, 255), 4, tipLength=0.4)


def render_minimap(img: np.ndarray, env, cx: int = MAP_CX, cy: int = MAP_CY, r: int = MAP_R) -> None:
    """圆形小地图：底色 + 范围内实体点 + 朝向扇形。双约定（env.minimap_north_up）：

    - north-up（默认，与真实游戏一致，RESEARCH §4.1 源码证据）：地图北向固定，
      实体点角 = **绝对方位**，扇形随 heading 旋转；
    - heading-up（对照）：地图随 heading 旋转，实体点角 = **相对方位**，扇形固定朝上。
    Navigator 在线判别约定并把方位统一换算成相对值再伺服。
    """
    w = env.world
    north = bool(getattr(env, "minimap_north_up", True))
    cv2.circle(img, (cx, cy), r + 4, (50, 50, 54), -1)
    cv2.circle(img, (cx, cy), r, (66, 92, 58), -1)
    # 简单地形感：道路条纹（与实体点同一坐标系）
    a = math.radians(0.0 if north else w.heading)
    fwd = (math.sin(a), math.cos(a))     # 世界系里的"前"
    rgt = (math.cos(a), -math.sin(a))    # 世界系里的"右"
    for vec, thick in ((rgt, 10), (fwd, 8)):
        cv2.line(img, (int(cx - vec[0] * r), int(cy + vec[1] * r)),
                 (int(cx + vec[0] * r), int(cy - vec[1] * r)), (84, 110, 96), thick)
    k = r / MAP_RANGE_M  # 像素/米
    # 朝向扇形：半径 0.55r，半角 32 度。north-up 时随 heading 旋转（真实游戏），
    # heading-up 时固定指向画面正上方（= 当前朝向）。
    # **必须画在实体点之前**：转向对准后目标点正好落在扇形里，
    # 若扇形盖住它，视觉伺服就会"对准即丢失目标"，来回震荡。
    half = 32
    center_ang = -90.0 + (w.heading if north else 0.0)
    sector_r = int(r * 0.55)
    ry0, ry1 = max(0, cy - r - 2), min(img.shape[0], cy + r + 3)
    rx0, rx1 = max(0, cx - r - 2), min(img.shape[1], cx + r + 3)
    roi = img[ry0:ry1, rx0:rx1]
    overlay = roi.copy()
    cv2.ellipse(overlay, (cx - rx0, cy - ry0), (sector_r, sector_r), 0,
                center_ang - half, center_ang + half, (140, 235, 255), -1)
    cv2.addWeighted(overlay, 0.55, roi, 0.45, 0, dst=roi)


    def to_map(wx: float, wy: float) -> tuple[int, int] | None:
        dx, dy = wx - w.px, wy - w.py
        f = dx * fwd[0] + dy * fwd[1]   # 前向分量（米）
        g = dx * rgt[0] + dy * rgt[1]   # 右向分量（米）
        if math.hypot(f, g) > MAP_RANGE_M - 6 / k:
            return None
        return int(cx + g * k), int(cy - f * k)

    for name, wx, wy in w.warps:
        p = to_map(wx, wy)
        if p:
            cv2.circle(img, p, 4, (200, 200, 60), -1)
    for c in w.chests:
        if not c.opened:
            p = to_map(c.x, c.y)
            if p:
                cv2.rectangle(img, (p[0] - 3, p[1] - 3), (p[0] + 3, p[1] + 3), (60, 210, 240), -1)
    for h in w.harvests:
        if not h.taken:
            p = to_map(h.x, h.y)
            if p:
                cv2.circle(img, p, 3, (90, 220, 90), -1)
    for n in w.npcs:
        p = to_map(n.x, n.y)
        if p:
            cv2.circle(img, p, 4, (235, 160, 60), -1)
    for e in w.enemies:
        if e.alive:
            p = to_map(e.x, e.y)
            if p:
                cv2.circle(img, p, 4, (70, 70, 235), -1)
    p = to_map(w.story_x, w.story_y)
    if p and not env.progress.get("main_story_finished"):
        cv2.circle(img, p, 5, (60, 200, 255), -1)

    cv2.circle(img, (cx, cy), 6, (255, 255, 255), -1)
    cv2.circle(img, (cx, cy), r, (170, 165, 150), 3)


def render_compass(img: np.ndarray, heading: float, texts: list | None = None) -> None:
    """顶部中央指南针条：水平刻度带随 heading 平移。"""
    x, y, w, h = COMPASS_X, COMPASS_Y, COMPASS_W, COMPASS_H
    fill_alpha(img, x, y, w, h, (18, 18, 22), 0.7)
    rect_border(img, x, y, w, h, (120, 115, 100), 1)
    labels = {0: "北", 90: "东", 180: "南", 270: "西"}
    strip = np.zeros((h, w), np.uint8)
    for deg in range(0, 360, 15):
        # 刻度在带上的位置：中心对应 heading，向右为角度增大
        for rep in (-360, 0, 360):
            sx = w // 2 + int((deg + rep - heading) * COMPASS_PPD)
            if 4 <= sx < w - 4:
                big = deg % 90 == 0
                cv2.line(strip, (sx, 6), (sx, 18 if big else 12), 255, 2 if big else 1)
                if big and texts is not None:
                    pass
    img[y:y + h, x:x + w][strip > 0] = (230, 230, 235)
    for deg, name in labels.items():
        for rep in (-360, 0, 360):
            sx = x + w // 2 + int((deg + rep - heading) * COMPASS_PPD)
            if x + 10 <= sx <= x + w - 10:
                put_text(img, name, sx, y + 18, 20, (250, 220, 120), align="center", record=texts)
    # 中心游标
    cv2.fillPoly(img, [np.array([[x + w // 2 - 6, y], [x + w // 2 + 6, y], [x + w // 2, y + 10]])],
                 (80, 200, 255))
    put_text(img, f"{int(heading % 360)}°", x + w // 2, y + h + 2, 16, (200, 200, 200),
             align="center", record=texts)


def render_interact_prompt(img: np.ndarray, label: str, rect, texts: list) -> None:
    """右下交互提示按钮（rect 来自 layout，含扰动偏移）。"""
    x, y, w, h = rect.x, rect.y, rect.w, rect.h
    fill_alpha(img, x - 14, y - 10, w + 28, h + 20, (0, 0, 0), 0.35)
    rounded_rect(img, x, y, w, h, (92, 70, 36), radius=12)
    rect_border(img, x, y, w, h, (225, 185, 100), 2)
    put_text(img, label, x + 20, y + (h - 28) // 2, 28, (250, 245, 230), record=texts)
    put_text(img, "[F]", x + w - 56, y + (h - 24) // 2, 24, (220, 220, 160), record=texts)


def render_hotkey_bar(img: np.ndarray, rect, texts: list) -> None:
    """底部快捷键条。"""
    x, y, w, h = rect.x, rect.y, rect.w, rect.h
    fill_alpha(img, x, y, w, h, (16, 16, 20), 0.55)
    n = 6
    cell = w // n
    names = ["技能", "战技", "终结技", "跳跃", "交互", "疾跑"]
    for i, nm in enumerate(names):
        cx0 = x + i * cell
        cv2.circle(img, (cx0 + cell // 2, y + h // 2), 24, (58, 56, 62), -1)
        cv2.circle(img, (cx0 + cell // 2, y + h // 2), 24, (140, 135, 120), 2)
        put_text(img, nm, cx0 + cell // 2, y + h - 22, 16, (190, 190, 190),
                 align="center", record=texts)
