"""截图通道序（BGR/RGB）回归测试。

锁死"颜色和真实游戏相反但结果却正确"这一类隐蔽 bug：
模板匹配走灰度、神经网络训练与推理两端一致地错，识别结果看起来依然正常，
只有依赖色相的功能（小地图黄点找宝箱、红点找敌人、HSV 过滤）会静默失效。
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from astralpilot.capture.window import (
    WindowCapture,
    choose_backend,
    dib32_to_bgr,
    looks_like_channel_swap,
)
from astralpilot.cognition.navigator import DEFAULT_COLORS, Navigator, NavigatorConfig
from astralpilot.core.types import Frame, Rect


def test_mss_rgb_bytes_are_decoded_without_channel_swap():
    from mss.screenshot import ScreenShot

    bgra = np.array([[[11, 22, 33, 255], [0, 0, 255, 255]],
                     [[255, 0, 0, 255], [60, 215, 240, 255]]], dtype=np.uint8)
    shot = ScreenShot.from_size(bytearray(bgra.tobytes()), 2, 2)
    capture = WindowCapture(hwnd=123)
    capture.window = SimpleNamespace(client=(40, 50, 42, 52))
    capture._mss = Mock()
    capture._mss.grab.return_value = shot
    image = capture._grab_mss()
    np.testing.assert_array_equal(image, bgra[:, :, :3])
    assert image.flags.c_contiguous
    capture._mss.grab.assert_called_once_with({"left": 40, "top": 50, "width": 2, "height": 2})


@pytest.mark.parametrize("width,height,rgb", [(0, 2, b""), (2, 2, b"bad")])
def test_mss_rejects_invalid_buffer(width, height, rgb):
    from astralpilot.core.exceptions import CaptureError

    capture = WindowCapture(hwnd=123)
    capture.window = SimpleNamespace(client=(0, 0, 2, 2))
    capture._mss = Mock()
    capture._mss.grab.return_value = SimpleNamespace(width=width, height=height, rgb=rgb)
    with pytest.raises(CaptureError, match="mss 返回非法帧"):
        capture._grab_mss()


def test_dib32_preserves_bgr_order():
    """GetDIBits(BI_RGB,32bpp) 内存序是 B,G,R,A —— 取前 3 通道即 BGR，不得再翻转。"""
    dib = np.zeros((6, 6, 4), np.uint8)
    dib[..., 0] = 11   # B
    dib[..., 1] = 22   # G
    dib[..., 2] = 33   # R
    dib[..., 3] = 255  # A
    out = dib32_to_bgr(dib)
    assert out.shape == (6, 6, 3)
    assert tuple(out[0, 0]) == (11, 22, 33), f"通道序被破坏: {tuple(out[0, 0])}"
    assert out.flags["C_CONTIGUOUS"]


def test_dib32_rejects_bad_shape():
    with pytest.raises(ValueError):
        dib32_to_bgr(np.zeros((4, 4), np.uint8))


def test_hsv_semantics_under_bgr_convention():
    """BGR 约定下，纯红/纯蓝/宝箱黄必须落在导航器使用的 HSV 区间内。"""
    def hsv_of(bgr):
        img = np.zeros((8, 8, 3), np.uint8)
        img[:, :] = bgr
        return tuple(int(x) for x in cv2.cvtColor(img, cv2.COLOR_BGR2HSV)[4, 4])

    assert hsv_of((0, 0, 255))[0] < 10 or hsv_of((0, 0, 255))[0] > 170   # 红
    assert 100 <= hsv_of((255, 0, 0))[0] <= 140                          # 蓝
    lo, hi = DEFAULT_COLORS["chest"][0], DEFAULT_COLORS["chest"][1]
    h = hsv_of((60, 215, 240))[0]
    assert lo[0] <= h <= hi[0], f"宝箱黄 H={h} 不在配置区间 [{lo[0]},{hi[0]}]"


def test_channel_swap_detector():
    a = np.zeros((24, 24, 3), np.uint8)
    a[:, :] = (0, 0, 255)
    b = np.ascontiguousarray(a[:, :, ::-1])
    assert looks_like_channel_swap(a, b) is True
    assert looks_like_channel_swap(a, a) is False
    # 尺寸不同也能比较（取交集）
    c = np.zeros((30, 20, 3), np.uint8)
    c[:, :] = (0, 0, 255)
    assert looks_like_channel_swap(a, c[:, :, ::-1]) is True


def test_navigator_color_detection_requires_correct_channel_order():
    """端到端验证：只有通道序正确，小地图上的黄色宝箱点才能被检出。

    这条测试直接锁死"颜色反了但结果正确"的隐蔽失效模式——
    如果哪天某条截图路径把 BGR 写成了 RGB，这个测试会立刻红。
    """
    img = np.full((1080, 1920, 3), 24, np.uint8)
    rect = Rect(30, 30, 260, 260)
    cv2.circle(img, (rect.cx, rect.cy), 126, (46, 74, 46), -1)
    # 用 BGR 画一个"宝箱黄"点，位于小地图中心右上方 60px
    cv2.circle(img, (rect.cx + 60, rect.cy - 40), 7, (60, 215, 240), -1)
    nav = Navigator(NavigatorConfig(minimap_rect=rect))
    snap = nav.scan(Frame(image=img, seq=1))
    chests = snap.by_kind("chest")
    assert chests, "BGR 约定的黄色宝箱点未被检出（通道序可能被翻转）"
    t = chests[0]
    assert abs(t.dx - 60) < 12 and abs(t.dy + 40) < 12, f"光点定位偏差过大: dx={t.dx} dy={t.dy}"
    # 方位角：右上方 => bearing 应为正（顺时针，0=正前方）
    assert 20 < t.bearing < 80, f"方位角错误: {t.bearing}"

    # 反证：把同一帧通道翻转后，必须检不到（说明检测确实依赖正确通道序）
    flipped = np.ascontiguousarray(img[:, :, ::-1])
    snap2 = nav.scan(Frame(image=flipped, seq=2))
    assert not snap2.by_kind("chest"), "通道翻转后仍能检出黄点，说明颜色检测没有真正生效"


# 说明：本项目 site-packages 中存在同名 `tests` 包，测试模块之间不能用
# `from tests.xxx import ...` 的绝对导入，故此处不依赖其它测试模块。


# --------------------------------------------------------------------------- #
# 后台/遮挡时的截图后端选择（M7A 的核心设计：后台也要拿到游戏自己的画面）
# --------------------------------------------------------------------------- #
def test_backend_choice_prefers_printwindow_when_background_or_occluded():
    assert choose_backend(foreground=True, occluded=False, iconic=False) == "mss"
    assert choose_backend(foreground=True, occluded=True, iconic=False) == "printwindow"
    assert choose_backend(foreground=False, occluded=False, iconic=False) == "printwindow"
    assert choose_backend(foreground=False, occluded=True, iconic=False) == "printwindow"


def test_backend_choice_refuses_minimized_window():
    """最小化时 PrintWindow 只能拿到过期/空白内容，必须拒绝而不是喂垃圾给识别层。"""
    assert choose_backend(foreground=False, occluded=False, iconic=True) == "none"
    assert choose_backend(foreground=True, occluded=False, iconic=True) == "none"


def test_backend_choice_respects_explicit_preference():
    assert choose_backend(foreground=True, occluded=False, iconic=False, pref="printwindow") == "printwindow"
    assert choose_backend(foreground=False, occluded=True, iconic=False, pref="mss") == "mss"
