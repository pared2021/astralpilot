"""按一下：输入控制器抽象。

安全边界（见 docs/DISCLAIMER.md）：只使用用户态系统级输入模拟，
不读写游戏内存、不注入 DLL、不加载内核驱动。
"""

from __future__ import annotations

import abc
import random
import threading
import time

from astralpilot.core.types import Action, ActionKind, ActionResult, Frame


class ControllerCancelledError(RuntimeError):
    pass


class Controller(abc.ABC):
    """输入控制器。接收逻辑坐标 Action，自行换算到设备坐标。"""

    name: str = "base"

    #: 只有纯合成控制器允许在 unknown 时执行恢复动作；真实输入后端必须保持 False。
    allows_unknown_recovery: bool = False

    #: 当前帧，用于逻辑坐标 -> 真实坐标换算；由引擎每帧刷新
    scale: float = 1.0
    scale_y: float = 1.0
    origin_x: int = 0
    origin_y: int = 0

    def __init__(self, humanize: bool = True, jitter_px: int = 2) -> None:
        self.humanize = humanize
        self.jitter_px = jitter_px
        self._stop_event = threading.Event()

    def request_stop(self) -> None:
        self._stop_event.set()

    def reset_stop(self) -> None:
        self._stop_event.clear()

    def _raise_if_cancelled(self) -> None:
        if self._stop_event.is_set():
            raise ControllerCancelledError("已请求停止输入")

    def _wait(self, seconds: float) -> None:
        if self._stop_event.wait(max(0.0, seconds)):
            raise ControllerCancelledError("已请求停止输入")

    @abc.abstractmethod
    def open(self) -> None: ...

    @abc.abstractmethod
    def _execute(self, action: Action) -> None:
        """子类实现真正的设备调用，坐标已是设备坐标。"""

    def close(self) -> None:  # noqa: B027
        pass

    # -- 坐标换算 -- #
    def bind_frame(self, frame: Frame, origin: tuple[int, int] = (0, 0)) -> None:
        self.scale = frame.scale
        self.scale_y = frame.scale_y
        self.origin_x, self.origin_y = origin

    def to_device(self, lx: float, ly: float) -> tuple[int, int]:
        x = int(round(lx * self.scale)) + self.origin_x
        y = int(round(ly * self.scale_y)) + self.origin_y
        if self.humanize and self.jitter_px:
            x += random.randint(-self.jitter_px, self.jitter_px)
            y += random.randint(-self.jitter_px, self.jitter_px)
        return x, y

    # -- 统一入口 -- #
    def send(self, action: Action) -> ActionResult:
        t0 = time.perf_counter()
        try:
            self._raise_if_cancelled()
            if action.kind is ActionKind.WAIT:
                self._wait(action.wait)
            elif action.kind is ActionKind.NOOP:
                pass
            else:
                self._execute(action)
            self._raise_if_cancelled()
            if self.humanize:
                lo, hi = (0.04, 0.11) if action.kind in _MOUSE_KINDS else (0.03, 0.08)
                self._wait(random.uniform(lo, hi))
            return ActionResult(ok=True, action=action, elapsed_ms=(time.perf_counter() - t0) * 1000)
        except ControllerCancelledError as e:
            return ActionResult(
                ok=False,
                action=action,
                elapsed_ms=(time.perf_counter() - t0) * 1000,
                error=f"ControllerCancelledError: {e}",
                delivered=False,
            )
        except Exception as e:  # noqa: BLE001
            return ActionResult(
                ok=False,
                action=action,
                elapsed_ms=(time.perf_counter() - t0) * 1000,
                error=f"{type(e).__name__}: {e}",
                delivered=False,
            )

    def __enter__(self) -> "Controller":
        self.open()
        return self

    def __exit__(self, *exc) -> None:
        self.close()


_MOUSE_KINDS = {
    ActionKind.CLICK,
    ActionKind.RIGHT_CLICK,
    ActionKind.DOUBLE_CLICK,
    ActionKind.DRAG,
    ActionKind.MOVE,
    ActionKind.SCROLL,
}


class RecordingController(Controller):
    """装饰器：记录所有下发动作（供合成环境回放、GUI 展示、经验提取）。"""

    def __init__(self, inner: Controller) -> None:
        super().__init__(humanize=False)
        self.inner = inner
        self.history: list[tuple[float, Action, ActionResult]] = []

    def open(self) -> None:
        self.inner.open()

    def close(self) -> None:
        self.inner.close()

    def request_stop(self) -> None:
        self.inner.request_stop()

    def reset_stop(self) -> None:
        self.inner.reset_stop()

    def release_all(self) -> None:
        if hasattr(self.inner, "release_all"):
            self.inner.release_all()

    def bind_frame(self, frame: Frame, origin: tuple[int, int] = (0, 0)) -> None:
        self.inner.bind_frame(frame, origin)
        self.scale, self.scale_y = self.inner.scale, self.inner.scale_y
        self.origin_x, self.origin_y = self.inner.origin_x, self.inner.origin_y

    @property
    def allows_unknown_recovery(self) -> bool:
        return getattr(self.inner, "allows_unknown_recovery", False) is True

    def _execute(self, action: Action) -> None:
        raise NotImplementedError

    def send(self, action: Action) -> ActionResult:
        res = self.inner.send(action)
        self.history.append((time.time(), action, res))
        return res
