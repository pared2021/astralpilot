"""轻量图像感知哈希，不依赖神经网络运行时。"""

from __future__ import annotations

import cv2
import numpy as np


def perceptual_hash(image: np.ndarray | None) -> int | None:
    if image is None or image.size == 0:
        return None
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA)
    coefficients = cv2.dct(np.float32(small))[:8, :8].reshape(-1)
    median = float(np.median(coefficients))
    value = 0
    for coefficient in coefficients:
        value = (value << 1) | int(coefficient > median)
    return value
