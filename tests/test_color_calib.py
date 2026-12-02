"""颜色标定采样：在合成小地图上采样敌人红点/扇形，验证 lo/hi 覆盖目标且不误纳底色。"""
from __future__ import annotations

import cv2
import numpy as np

from astralpilot.perception.color_calib import sample_hsv_range, wraps_hue
from mockgame.env import MockHSREnv


def _world_img() -> np.ndarray:
    env = MockHSREnv(seed=5, scenario="farming")
    env.reset()
    env.force_screen("world")
    return env.render()


def test_sample_covers_enemy_dot_and_excludes_base():
    env = MockHSREnv(seed=5, scenario="farming")
    env.reset()
    env.force_screen("world")
    w = env.world
    foe = w.enemies[0]
    w.chests.clear()
    w.harvests.clear()
    w.npcs.clear()
    w.warps.clear()
    w.enemies.clear()
    w.enemies.append(foe)
    foe.alive = True
    # 小地图中心 (160,160)、半径 130、30m → 像素/米 ≈ 4.33；把敌人放到正东 12m
    foe.x, foe.y = w.px + 12.0, w.py
    env.progress["main_story_finished"] = True   # 关掉主线青色标记，避免盖住红点
    img = env.render()
    # 自定位红点（不硬编码像素/米比例）：小地图区域内红色连通域质心（BGR 阈值）
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    roi = img[30:290, 30:290]
    b, g, r = roi[:, :, 0].astype(int), roi[:, :, 1].astype(int), roi[:, :, 2].astype(int)
    ys, xs = np.nonzero((r > 180) & (g < 120) & (b < 120))
    assert len(xs) > 20
    px, py = int(xs.mean()) + 30, int(ys.mean()) + 30
    assert px > 160 and abs(py - 160) < 6, (px, py)   # 正东方向
    lo, hi = sample_hsv_range(img, px, py, radius=2)
    dot = hsv[py, px]
    assert all(lo[i] <= dot[i] <= hi[i] for i in range(3)), (lo, hi, dot)
    base = hsv[py, px + 8]   # 红点外的底色/条纹
    inside = all(lo[i] <= base[i] <= hi[i] for i in range(3))
    assert not inside, (lo, hi, base)


def test_sample_player_fan_range_matches_navigator_default():
    env = MockHSREnv(seed=5, scenario="farming")
    env.reset()
    env.force_screen("world")
    w = env.world
    w.chests.clear()
    w.harvests.clear()
    w.npcs.clear()
    w.warps.clear()
    w.enemies.clear()
    env.progress["main_story_finished"] = True
    img = env.render()
    # 扇形内一点（中心上方 30px，north-up heading=0 时扇形朝上）
    lo, hi = sample_hsv_range(img, 160, 130, radius=2)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    fan = hsv[130, 160]
    assert all(lo[i] <= fan[i] <= hi[i] for i in range(3)), (lo, hi, fan)
    from astralpilot.cognition.navigator import DEFAULT_COLORS
    dlo, dhi = DEFAULT_COLORS["player"]
    assert all(dlo[i] <= fan[i] <= dhi[i] for i in range(3)), (dlo, dhi, fan)


def test_out_of_image_raises_and_hue_wrap_flag():
    img = _world_img()
    try:
        sample_hsv_range(img, 5000, 5000)
    except ValueError:
        pass
    else:
        raise AssertionError("越界采样应抛 ValueError")
    assert wraps_hue([0, 100, 100], [179, 255, 255]) is True
    assert wraps_hue([20, 60, 140], [45, 140, 215]) is False