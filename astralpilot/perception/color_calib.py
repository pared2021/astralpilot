"""小地图颜色标定：在截图上采样 HSV 邻域，生成 NavigatorConfig.colors 的 lo/hi。

真实游戏的小地图配色与合成环境不同，Navigator 的默认 HSV 阈值必须现场标定。
采样取邻域 5/95 百分位再加裕量，避免单像素噪声；红色（H 跨 0/179 回绕）需同时
标定 enemy 与 enemy2 两段（本函数不做回绕拆分，输出里会提示）。
"""
from __future__ import annotations

import cv2
import numpy as np

KINDS = ("chest", "enemy", "enemy2", "harvest", "npc", "warp", "objective", "player")


def sample_hsv_range(img: np.ndarray, x: int, y: int, radius: int = 3,
                     margin: tuple[int, int, int] = (5, 15, 15)) -> tuple[list[int], list[int]]:
    """取 (x,y) 邻域 HSV 的 5/95 百分位 ± 裕量，返回 (lo, hi)。"""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    h, w = hsv.shape[:2]
    x0, x1 = max(0, x - radius), min(w, x + radius + 1)
    y0, y1 = max(0, y - radius), min(h, y + radius + 1)
    patch = hsv[y0:y1, x0:x1].reshape(-1, 3)
    if patch.size == 0:
        raise ValueError(f"采样点 ({x},{y}) 超出图像 {w}x{h}")
    lo = np.percentile(patch, 5, axis=0).astype(int)
    hi = np.percentile(patch, 95, axis=0).astype(int)
    lo = np.clip(lo - np.array(margin), 0, [179, 255, 255]).tolist()
    hi = np.clip(hi + np.array(margin), 0, [179, 255, 255]).tolist()
    return lo, hi


def wraps_hue(lo: list[int], hi: list[int]) -> bool:
    """红色等跨 0/179 回绕的色相：邻域百分位会把 H 拉成无效宽区间。"""
    return hi[0] - lo[0] > 90