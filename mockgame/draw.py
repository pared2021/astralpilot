"""基础绘制工具：中文文本渲染（PIL + 缓存）、常用矢量图元。

所有绘制均发生在逻辑坐标系 1920x1080 的 BGR numpy 画布上。
"""

from __future__ import annotations

import os
from typing import Sequence

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

LOGICAL_W = 1920
LOGICAL_H = 1080

_FONT_CANDIDATES = (
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/simsun.ttc",
)

_font_cache: dict[int, ImageFont.FreeTypeFont] = {}
_mask_cache: dict[tuple[str, int], np.ndarray] = {}
FONT_PATH: str = ""


def _resolve_font_path() -> str:
    global FONT_PATH
    if FONT_PATH:
        return FONT_PATH
    for p in _FONT_CANDIDATES:
        if os.path.exists(p):
            FONT_PATH = p
            return p
    raise RuntimeError("未找到可用中文字体: " + ", ".join(_FONT_CANDIDATES))


def get_font(size: int) -> ImageFont.FreeTypeFont:
    if size not in _font_cache:
        _font_cache[size] = ImageFont.truetype(_resolve_font_path(), size)
    return _font_cache[size]


def _text_mask(text: str, size: int) -> np.ndarray:
    """渲染文本为 float32 alpha 掩码（0~1），带 2px 边距，结果缓存。"""
    key = (text, size)
    if key in _mask_cache:
        return _mask_cache[key]
    font = get_font(size)
    probe = ImageDraw.Draw(Image.new("L", (8, 8)))
    bbox = probe.textbbox((0, 0), text, font=font)
    w = max(1, bbox[2] - bbox[0]) + 4
    h = max(1, bbox[3] - bbox[1]) + 4
    img = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(img)
    d.text((2 - bbox[0], 2 - bbox[1]), text, font=font, fill=255)
    mask = np.asarray(img, dtype=np.float32) / 255.0
    _mask_cache[key] = mask
    return mask


def text_size(text: str, size: int) -> tuple[int, int]:
    m = _text_mask(text, size)
    return int(m.shape[1]), int(m.shape[0])


def put_text(
    img: np.ndarray,
    text: str,
    x: int,
    y: int,
    size: int = 28,
    color: Sequence[int] = (255, 255, 255),
    align: str = "left",
    record: list | None = None,
    shadow: bool = False,
) -> tuple[int, int, int, int]:
    """在 BGR 画布上绘制中文文本，返回逻辑 (x, y, w, h)。

    align: left=左上角对齐 x,y；center=x,y 为顶边中点。
    record: 若非 None，追加 {"text":..., "rect":{"x","y","w","h"}} 供 OCR 真值。
    """
    if not text:
        return (x, y, 0, 0)
    mask = _text_mask(text, size)
    h, w = mask.shape
    if align == "center":
        x = x - w // 2
    x0, y0 = int(x), int(y)
    x1, y1 = min(img.shape[1], x0 + w), min(img.shape[0], y0 + h)
    sx0, sy0 = max(0, x0), max(0, y0)
    if x1 <= sx0 or y1 <= sy0:
        return (x0, y0, w, h)
    sub = mask[sy0 - y0 : y1 - y0, sx0 - x0 : x1 - x0]
    region = img[sy0:y1, sx0:x1]
    if shadow:
        sh = np.clip(region.astype(np.float32) * 0.35, 0, 255)
        region[:] = sh.astype(np.uint8)
    a = sub[:, :, None]
    c = np.array(color, dtype=np.float32)
    img[sy0:y1, sx0:x1] = (region.astype(np.float32) * (1 - a) + c * a).astype(np.uint8)
    if record is not None:
        record.append({"text": text, "rect": {"x": x0, "y": y0, "w": w, "h": h}})
    return (x0, y0, w, h)


def wrap_text(text: str, max_chars: int) -> list[str]:
    """按字符数粗略折行（中文按 1 字符计）。"""
    lines: list[str] = []
    while len(text) > max_chars:
        lines.append(text[:max_chars])
        text = text[max_chars:]
    if text:
        lines.append(text)
    return lines or [""]


def rounded_rect(
    img: np.ndarray,
    x: int,
    y: int,
    w: int,
    h: int,
    color: Sequence[int],
    radius: int = 10,
    thickness: int = -1,
) -> None:
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(img.shape[1], x + w), min(img.shape[0], y + h)
    if x1 <= x0 or y1 <= y0:
        return
    overlay = np.zeros((y1 - y0, x1 - x0, 3), dtype=np.uint8)
    cv2.rectangle(overlay, (radius, 0), (x1 - x0 - radius, y1 - y0), color, -1)
    cv2.rectangle(overlay, (0, radius), (x1 - x0, y1 - y0 - radius), color, -1)
    for cx, cy in ((radius, radius), (x1 - x0 - radius - 1, radius),
                   (radius, y1 - y0 - radius - 1), (x1 - x0 - radius - 1, y1 - y0 - radius - 1)):
        cv2.circle(overlay, (cx, cy), radius, color, -1)
    if thickness < 0:
        img[y0:y1, x0:x1] = overlay
    else:
        m = overlay.any(axis=2)
        img[y0:y1, x0:x1][m] = color


def rect_border(img: np.ndarray, x: int, y: int, w: int, h: int,
                color: Sequence[int], thickness: int = 2) -> None:
    cv2.rectangle(img, (x, y), (x + w - 1, y + h - 1), tuple(int(c) for c in color), thickness)


_fill_lut_cache: dict[tuple, np.ndarray] = {}


def fill_alpha(img: np.ndarray, x: int, y: int, w: int, h: int,
               color: Sequence[int], alpha: float) -> None:
    """半透明矩形叠加：用每通道 256 级 LUT（缓存）实现，速度远优于浮点运算。"""
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(img.shape[1], x + w), min(img.shape[0], y + h)
    if x1 <= x0 or y1 <= y0:
        return
    key = (tuple(int(c) for c in color), round(float(alpha), 3))
    lut = _fill_lut_cache.get(key)
    if lut is None:
        xs = np.arange(256, dtype=np.float32)
        lut = np.stack([np.clip(xs * (1 - alpha) + float(color[i]) * alpha, 0, 255).astype(np.uint8)
                        for i in range(3)], axis=-1).reshape(1, 256, 3)
        _fill_lut_cache[key] = lut
    img[y0:y1, x0:x1] = cv2.LUT(img[y0:y1, x0:x1], lut)


def hbar(img: np.ndarray, x: int, y: int, w: int, h: int, frac: float,
         color: Sequence[int], bg: Sequence[int] = (40, 40, 44), border: Sequence[int] | None = (90, 90, 96)) -> None:
    """水平进度条。"""
    frac = float(np.clip(frac, 0.0, 1.0))
    rounded_rect(img, x, y, w, h, bg, radius=h // 2)
    if frac > 0:
        rounded_rect(img, x + 2, y + 2, max(6, int((w - 4) * frac)), h - 4, color, radius=(h - 4) // 2)
    if border is not None:
        cv2.rectangle(img, (x, y), (x + w - 1, y + h - 1), tuple(border), 1)


_gradient_cache: dict[tuple, np.ndarray] = {}


def gradient_bg(img: np.ndarray, top: Sequence[int], bottom: Sequence[int]) -> None:
    """垂直线性渐变铺满整幅画布（按参数缓存，避免重复计算）。"""
    h, wd = img.shape[:2]
    key = (h, wd, tuple(top), tuple(bottom))
    grad = _gradient_cache.get(key)
    if grad is None:
        t = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None, None]
        c0 = np.array(top, dtype=np.float32)
        c1 = np.array(bottom, dtype=np.float32)
        grad = np.broadcast_to((c0 * (1 - t) + c1 * t).astype(np.uint8), (h, wd, 3)).copy()
        _gradient_cache[key] = grad
    img[:] = grad


def star_field(img: np.ndarray, rng, count: int = 160) -> None:
    """随机星点（rng 为 np.random.Generator，固定种子保证确定性）。"""
    h, w = img.shape[:2]
    xs = rng.integers(0, w, count)
    ys = rng.integers(0, h, count)
    bs = rng.integers(90, 256, count)
    for x, y, b in zip(xs, ys, bs):
        r = 1 if b < 200 else 2
        cv2.circle(img, (int(x), int(y)), r, (int(b), int(b), int(b * 0.9)), -1)


def item_cell(img: np.ndarray, x: int, y: int, size: int, glyph_color: Sequence[int],
              glyph: str, label: str = "", texts: list | None = None, enabled: bool = True) -> None:
    """通用物品/图标格子：深色底 + 彩色几何图形 + 下方文字。"""
    bg = (58, 56, 52) if enabled else (40, 40, 40)
    rounded_rect(img, x, y, size, size, bg, radius=8)
    rect_border(img, x, y, size, size, (120, 112, 92) if enabled else (70, 70, 70), 2)
    cx, cy = x + size // 2, y + size // 2
    r = size // 3
    col = tuple(int(c) for c in glyph_color) if enabled else (90, 90, 90)
    if glyph == "circle":
        cv2.circle(img, (cx, cy), r, col, -1)
    elif glyph == "diamond":
        cv2.fillPoly(img, [np.array([[cx, cy - r], [cx + r, cy], [cx, cy + r], [cx - r, cy]])], col)
    elif glyph == "tri":
        cv2.fillPoly(img, [np.array([[cx, cy - r], [cx + r, cy + r], [cx - r, cy + r]])], col)
    elif glyph == "square":
        cv2.rectangle(img, (cx - r, cy - r), (cx + r, cy + r), col, -1)
    elif glyph == "star":
        pts = []
        for i in range(10):
            ang = np.pi / 2 + i * np.pi / 5
            rr = r if i % 2 == 0 else r * 0.45
            pts.append([int(cx + rr * np.cos(ang)), int(cy - rr * np.sin(ang))])
        cv2.fillPoly(img, [np.array(pts)], col)
    elif glyph == "hex":
        pts = [[int(cx + r * np.cos(np.pi / 3 * i)), int(cy + r * np.sin(np.pi / 3 * i))] for i in range(6)]
        cv2.fillPoly(img, [np.array(pts)], col)
    else:  # cross
        cv2.rectangle(img, (cx - r // 3, cy - r), (cx + r // 3, cy + r), col, -1)
        cv2.rectangle(img, (cx - r, cy - r // 3), (cx + r, cy + r // 3), col, -1)
    if label:
        put_text(img, label, cx, y + size + 6, 20, (210, 210, 210) if enabled else (110, 110, 110),
                 align="center", record=texts)


def button(img: np.ndarray, x: int, y: int, w: int, h: int, label: str,
           texts: list | None = None, enabled: bool = True, highlight: bool = False,
           font: int = 26) -> None:
    """通用按钮：圆角底 + 居中文字。"""
    if enabled:
        bg = (110, 82, 38) if highlight else (72, 66, 58)
        bd = (215, 178, 98) if highlight else (150, 142, 126)
        fg = (250, 245, 230)
    else:
        bg, bd, fg = (46, 46, 48), (78, 78, 82), (120, 120, 124)
    rounded_rect(img, x, y, w, h, bg, radius=min(12, h // 2))
    rect_border(img, x, y, w, h, bd, 2)
    put_text(img, label, x + w // 2, y + (h - font) // 2 - 2, font, fg, align="center", record=texts)


def panel(img: np.ndarray, x: int, y: int, w: int, h: int, title: str = "",
          texts: list | None = None, bg: Sequence[int] = (30, 28, 32), alpha: float = 0.96) -> None:
    """通用面板：半透明底 + 边框 + 可选标题。"""
    fill_alpha(img, x, y, w, h, bg, alpha)
    rect_border(img, x, y, w, h, (120, 110, 86), 2)
    cv2.line(img, (x, y + 64), (x + w, y + 64), (120, 110, 86), 1)
    if title:
        put_text(img, title, x + w // 2, y + 16, 32, (232, 214, 170), align="center", record=texts)
