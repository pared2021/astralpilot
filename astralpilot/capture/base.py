"""拍一张：截图源抽象。

真实游戏与合成环境实现同一接口，因此引擎/识别/决策代码零改动即可在两者间切换，
这也是本项目"无游戏也能验证"的关键。
"""

from __future__ import annotations

import abc
import time

import numpy as np

from astralpilot.core.types import Frame


class CaptureSource(abc.ABC):
    """截图源。所有实现返回真实像素的 BGR ndarray。"""

    name: str = "base"

    @abc.abstractmethod
    def open(self) -> None:
        """初始化设备/窗口句柄。失败抛 CaptureError。"""

    @abc.abstractmethod
    def grab(self) -> np.ndarray:
        """抓取一帧 BGR 图像。失败抛 CaptureError。"""

    def close(self) -> None:  # noqa: B027
        """释放资源。"""

    # -- 通用能力 -- #
    def __enter__(self) -> "CaptureSource":
        self.open()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    @property
    def is_open(self) -> bool:
        return getattr(self, "_opened", False)


class FrameProducer:
    """把 CaptureSource 包装成带序号/限频/统计的帧流。"""

    def __init__(self, source: CaptureSource, fps_limit: float = 15.0, source_name: str = "") -> None:
        self.source = source
        self.fps_limit = max(0.0, fps_limit)
        self._seq = 0
        self._min_dt = 1.0 / fps_limit if fps_limit > 0 else 0.0
        self._last = 0.0
        self.stats = {"frames": 0, "grab_ms": 0.0, "errors": 0}
        self.source_name = source_name or getattr(source, "name", "unknown")

    def open(self) -> None:
        self.source.open()

    def close(self) -> None:
        self.source.close()

    def next(self) -> Frame:
        if self._min_dt:
            wait = self._min_dt - (time.perf_counter() - self._last)
            if wait > 0:
                time.sleep(wait)
        t0 = time.perf_counter()
        img = self.source.grab()
        ms = (time.perf_counter() - t0) * 1000
        # 真值必须在"抓到这一帧"的时刻读取：动作执行后环境状态会变，
        # 晚读一步会让识别准确率统计整体错位。
        truth_fn = getattr(self.source, "truth", None)
        meta = {"truth": truth_fn()} if callable(truth_fn) else {}
        self._last = time.perf_counter()
        self._seq += 1
        self.stats["frames"] += 1
        self.stats["grab_ms"] = ms
        return Frame(image=img, seq=self._seq, timestamp=time.time(), source=self.source_name,
                     meta=meta)

    @property
    def avg_grab_ms(self) -> float:
        return self.stats["grab_ms"]
