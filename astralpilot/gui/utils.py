"""GUI 工具函数：图像转换与格式化。"""

from __future__ import annotations

import time
from typing import Any

import cv2
import numpy as np
from PySide6.QtGui import QImage


def bgr_to_qimage(img: np.ndarray) -> QImage:
    """BGR ndarray -> QImage（必须 copy，否则底层缓冲释放后花屏）。"""
    rgb = cv2.cvtColor(np.ascontiguousarray(img), cv2.COLOR_BGR2RGB)
    h, w = rgb.shape[:2]
    return QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy()


def imread_unicode(path: str) -> np.ndarray | None:
    """支持中文路径的图像读取。"""
    try:
        return cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    except Exception:  # noqa: BLE001
        return None


def fmt_ts(ts: float | None = None) -> str:
    return time.strftime("%H:%M:%S", time.localtime(ts or time.time()))


def short(v: Any, limit: int = 60) -> str:
    """把任意值压成单行短字符串，供表格显示。"""
    s = str(v)
    s = s.replace("\n", " ")
    return s if len(s) <= limit else s[: limit - 1] + "…"


def format_vetoes(items: Any, limit: int = 240) -> str:
    if not isinstance(items, list) or not items:
        return "—"
    rows: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        screen_id = str(item.get("screen_id") or "unknown")
        evidence = item.get("evidence")
        detail = ", ".join(str(value) for value in evidence) if isinstance(evidence, list) else str(evidence or "")
        rows.append(f"{screen_id}: {detail or 'veto'}")
    return short("；".join(rows), limit) if rows else "—"


def dict_rows(d: dict[str, Any]) -> list[tuple[str, str]]:
    """把嵌套 dict 摊平成 (键, 值字符串) 行，嵌套值用 short 压缩。"""
    rows: list[tuple[str, str]] = []
    for k, v in d.items():
        rows.append((str(k), short(v, 120)))
    return rows
