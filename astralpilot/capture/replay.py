"""拍一张：回放与合成截图源。

- `FileReplayCapture`：按顺序回放目录里的图片（录制复盘、离线调试识别层）
- `SyntheticCapture`：直接桥接 mockgame 合成环境，让整套引擎在无游戏时也能端到端跑
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from astralpilot.capture.base import CaptureSource
from astralpilot.core.exceptions import CaptureError
from astralpilot.core.logger import get_logger

log = get_logger("capture.replay")


class FileReplayCapture(CaptureSource):
    """从图片目录回放，支持循环与按帧号索引。"""

    name = "replay"

    def __init__(self, directory: str | Path, pattern: str = "*.png", loop: bool = True,
                 fps: float = 0.0) -> None:
        self.directory = Path(directory)
        self.pattern = pattern
        self.loop = loop
        self.min_dt = 1.0 / fps if fps > 0 else 0.0
        self.files: list[Path] = []
        self.index = 0
        self._opened = False
        self._last = 0.0

    def open(self) -> None:
        if not self.directory.exists():
            raise CaptureError(f"回放目录不存在: {self.directory}")
        self.files = sorted(list(self.directory.glob(self.pattern)) + list(self.directory.glob("*.jpg")))
        if not self.files:
            raise CaptureError(f"回放目录里没有图片: {self.directory} ({self.pattern})")
        self.index = 0
        self._opened = True
        log.info("回放截图源就绪：%d 帧 from %s", len(self.files), self.directory)

    def grab(self) -> np.ndarray:
        if not self.files:
            raise CaptureError("回放源未初始化")
        if self.min_dt:
            wait = self.min_dt - (time.perf_counter() - self._last)
            if wait > 0:
                time.sleep(wait)
        self._last = time.perf_counter()
        if self.index >= len(self.files):
            if not self.loop:
                raise CaptureError("回放结束")
            self.index = 0
        p = self.files[self.index]
        self.index += 1
        img = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise CaptureError(f"无法解码回放图片: {p}")
        return img

    def seek(self, i: int) -> None:
        self.index = max(0, min(i, len(self.files) - 1))


class SyntheticCapture(CaptureSource):
    """把任意"渲染函数"包装成截图源。默认桥接 mockgame.MockHSREnv。

    抓取时同步记录环境真值（screen_id / labels / progress）到 Frame.meta，
    这样评测的"识别准确率"对齐的是**被识别的那一帧**，而不是动作执行后的下一帧
    （曾因在动作之后才取真值，导致准确率统计整体错位一步）。
    """

    name = "synthetic"

    def __init__(self, render: Callable[[], np.ndarray], label: str = "mock", env: Any = None) -> None:
        self._render = render
        self._opened = False
        self.label = label
        self.env = env
        self.name = f"synthetic:{label}"

    @classmethod
    def from_env(cls, env) -> "SyntheticCapture":  # noqa: ANN001 - 避免对 mockgame 的硬依赖
        return cls(env.render, label=getattr(env, "scenario", "mock"), env=env)

    def open(self) -> None:
        img = self._render()
        if img is None or getattr(img, "size", 0) == 0:
            raise CaptureError("合成渲染返回空帧")
        self._opened = True

    def grab(self) -> np.ndarray:
        img = self._render()
        if img is None or img.size == 0:
            raise CaptureError("合成渲染返回空帧")
        return np.ascontiguousarray(img)

    def truth(self) -> dict[str, Any]:
        """当前帧的环境真值（仅供评测，决策层不得读取）。"""
        if self.env is None:
            return {}
        try:
            return {
                "screen_id": self.env.screen_id,
                "labels": dict(self.env.screen_labels),
                "progress": {k: v for k, v in dict(self.env.progress).items()
                             if isinstance(v, (int, float, bool, str))},
                "step_index": int(getattr(self.env, "step_index", 0) or 0),
            }
        except Exception:  # noqa: BLE001
            return {}
