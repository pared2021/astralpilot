"""按一下：输入控制器抽象。

安全边界（见 docs/DISCLAIMER.md）：只使用用户态系统级输入模拟，
不读写游戏内存、不注入 DLL、不加载内核驱动。
"""

from __future__ import annotations

import abc
import copy
import random
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator

from astralpilot.core.types import Action, ActionKind, ActionResult, Frame

#: 内部令牌定义在**策略模块**（authorization）：门禁的判定权与状态必须同源，
#: 控制器模块只负责查询、不能决定。令牌是模块级私有对象：Python 的导入机制
#: 决定了它可以被 import，因此本轮把风险降到"可审计"而不是"不可达"——
#: **任何经令牌进入门禁状态的动作都会写审计链**（gate_state 事件），
#: 绕开 send() 也不例外。真正的防线仍然是：产品代码里没有任何授权入口。
from astralpilot.action.authorization import _GATE_TOKEN  # noqa: E402

#: 显式登记的合成后端：只有登记过的类可以不受授权门禁约束。
#: 登记必须显式调用 register_synthetic_backend()，不能靠继承或类体属性蒙混。
_SYNTHETIC_BACKENDS: set[type] = set()

#: 门禁保留名：子类不得在类体里影子化，否则等于自己把门禁拆了。
#: 注意包含"执行点"方法（_require_authorized_or_release / _require_target_window_current 等）：
#: 只保护状态属性不够——子类覆写执行点同样能把门禁变成空操作。
_GATE_RESERVED_NAMES = frozenset({
    "requires_authorization",
    "_in_authorized_execute",
    "_in_release",
    "_auth_state",
    "_synthetic",
    "_enter_authorized_execution",
    "_exit_authorized_execution",
    "_enter_release",
    "_exit_release",
    "_require_authorized_or_release",
    "_require_target_window_current",
    "_authorize",
    "_authorize_direct",
    "_direct_scope",
    "_audit_chain_intact",
    "_record_delivery",
    "_safe_record_delivery",
    "_state_store",
})


def register_synthetic_backend(cls: type) -> type:
    """登记合成后端：只有不发真实输入的后端才允许登记（如 MockController）。"""
    _SYNTHETIC_BACKENDS.add(cls)
    return cls


class ControllerCancelledError(RuntimeError):
    pass


class _AuthState(threading.local):
    """线程局部的门禁状态。

    - active: send() 授权通过后、_execute 执行期间为 True；
    - release: 安全释放模式（只允许 key-up / mouse-up）；
    - action_intent: 当前已授权动作的 intent，供嵌套的底层调用继承。
    """

    active: bool = False
    release: bool = False
    action_intent: str = ""


class _AuthStateView:
    """门禁状态的**只读**视图。

    状态本体在策略模块（authorization）里，这里只做查询：
    写 active/release/action_intent 会抛 AttributeError，
    外部既改不了实例 __dict__，也拿不到权威状态。
    """

    __slots__ = ("_controller",)

    def __init__(self, controller: "Controller") -> None:
        object.__setattr__(self, "_controller", controller)

    @property
    def active(self) -> bool:
        from astralpilot.action.authorization import has_authorized_execution

        return has_authorized_execution(self._controller)

    @property
    def release(self) -> bool:
        from astralpilot.action.authorization import has_release

        return has_release(self._controller)

    @property
    def action_intent(self) -> str:
        from astralpilot.action.authorization import active_execution_intent

        return active_execution_intent(self._controller)


class _ControllerMeta(abc.ABCMeta):
    def __setattr__(cls, name, value):  # noqa: ANN001
        if name in _GATE_RESERVED_NAMES:
            raise TypeError("授权门禁状态不允许在类级别改写")
        super().__setattr__(name, value)


class Controller(abc.ABC, metaclass=_ControllerMeta):
    """输入控制器。接收逻辑坐标 Action，自行换算到设备坐标。"""

    name: str = "base"

    #: 只有纯合成控制器允许在 unknown 时执行恢复动作；真实输入后端必须保持 False。
    allows_unknown_recovery: bool = False

    def __init_subclass__(cls, **kwargs: Any) -> None:
        # 子类在类体里影子化门禁属性 == 自己把门禁拆了：直接拒绝创建。
        for reserved in _GATE_RESERVED_NAMES:
            if reserved in cls.__dict__:
                raise TypeError(f"子类不得影子化门禁属性：{reserved}（{cls.__name__}）")
        super().__init_subclass__(**kwargs)

    def __setattr__(self, name, value) -> None:  # noqa: ANN001
        if name in _GATE_RESERVED_NAMES or name == "_Controller__auth_state":
            raise AttributeError("授权门禁状态不允许在实例上改写")
        super().__setattr__(name, value)

    # ------------------------------------------------------------------ #
    # 门禁状态（全部线程局部，且不可从外部伪造）
    # ------------------------------------------------------------------ #
    @property
    def _auth_state(self) -> _AuthStateView:
        """线程局部门禁状态的只读视图（状态本体在策略模块里）。"""
        return _AuthStateView(self)

    @property
    def requires_authorization(self) -> bool:
        """真实输入后端必须过授权门禁；合成后端需显式登记。"""
        return type(self) not in _SYNTHETIC_BACKENDS

    @property
    def _in_authorized_execute(self) -> bool:
        """线程局部：仅在 send() 授权通过后、_execute 执行期间为 True。"""
        from astralpilot.action.authorization import has_authorized_execution

        return has_authorized_execution(self)

    @property
    def _in_release(self) -> bool:
        from astralpilot.action.authorization import has_release

        return has_release(self)

    @property
    def _current_action_intent(self) -> str:
        """当前已授权动作的 intent（供嵌套的底层调用继承）。"""
        from astralpilot.action.authorization import active_execution_intent

        return active_execution_intent(self)

    def _enter_authorized_execution(self, intent: str = "", *, _token: object = None) -> None:
        from astralpilot.action.authorization import enter_authorized_execution

        enter_authorized_execution(self, intent, token=_token)
        self._audit_gate_state("authorized_execution", intent)

    def _exit_authorized_execution(self) -> None:
        from astralpilot.action.authorization import exit_authorized_execution

        exit_authorized_execution(self)

    def _enter_release(self, *, _token: object = None) -> None:
        from astralpilot.action.authorization import enter_release

        enter_release(self, token=_token)
        self._audit_gate_state("release", "")

    def _audit_gate_state(self, state_name: str, detail: str = "") -> None:
        """进入门禁状态必须留痕。

        令牌可被 import，所以"拿到令牌就能静默开授权"是不可接受的；
        这里让每一次进入授权执行态/释放态都写进审计哈希链，
        绕开 send() 的调用同样看得见。审计写失败则立即急停（fail-closed）。
        """
        try:
            from astralpilot.action.authorization import record_gate_state

            record_gate_state(controller_name=self.name, state=state_name, detail=detail)
        except Exception:  # noqa: BLE001
            from astralpilot.action.authorization import emergency_stop

            emergency_stop(reason="gate_state_audit_failed")

    def _exit_release(self) -> None:
        from astralpilot.action.authorization import exit_release

        exit_release(self)

    #: 当前帧，用于逻辑坐标 -> 真实坐标换算；由引擎每帧刷新
    scale: float = 1.0
    scale_y: float = 1.0
    origin_x: int = 0
    origin_y: int = 0

    def __init__(self, humanize: bool = True, jitter_px: int = 2) -> None:
        self.humanize = humanize
        self.jitter_px = jitter_px
        self._stop_event = threading.Event()

    #: 当前正在执行的任务 id（由引擎在 run_task 时写入）。
    #: 授权必须绑定任务：门禁会比对 grant.task 与本值。
    task_id: str = ""

    def request_stop(self) -> None:
        self._stop_event.set()
        if self.requires_authorization:
            from astralpilot.action.authorization import emergency_stop

            emergency_stop(reason=f"controller:{self.name}")

    def _current_window_title(self) -> str | None:
        """真实后端必须返回当前目标窗口标题；返回 None 时门禁一律拒绝。"""
        return None

    def _current_window_hwnd(self) -> int | None:
        """真实后端必须返回当前目标窗口句柄；返回 None 时门禁一律拒绝。"""
        return None

    def _authorize(self, action: Action):  # noqa: ANN202
        from astralpilot.action.authorization import authorize_action

        return authorize_action(
            action,
            controller_name=self.name,
            window_title=self._current_window_title(),
            window_hwnd=self._current_window_hwnd(),
            task=self.task_id or None,
        )

    def _require_authorized_or_release(self, entry: str) -> None:
        """底层公开/半公开输入方法只能来自已授权 send()、已授权直连调用或安全释放路径。"""
        state = self._auth_state
        if state.release or state.active:
            return
        if state.action_intent:
            # 直连调用已经过了门禁（action_intent 只在授权成功后写入）
            return
        from astralpilot.action.authorization import authorize_direct_call

        authorize_direct_call(
            "",
            controller_name=f"{self.name}:{entry}",
            window_title=self._current_window_title(),
            window_hwnd=self._current_window_hwnd(),
            task=self.task_id or None,
        )

    def _authorize_direct(self, intent: str, entry: str, action: Action | None = None) -> str:
        """直连入口（绕过 send()）的授权判定；返回生效的 intent。"""
        from astralpilot.action.authorization import authorize_direct_call

        effective = str(intent or "")
        authorize_direct_call(
            effective,
            controller_name=f"{self.name}:{entry}",
            window_title=self._current_window_title(),
            window_hwnd=self._current_window_hwnd(),
            action=action,
            task=self.task_id or None,
        )
        return effective

    @contextmanager
    def _direct_scope(self, intent: str, entry: str,
                      action: Action | None = None) -> Iterator[str]:
        """直连授权作用域：授权通过后把 intent 传给嵌套的底层调用。"""
        effective = self._authorize_direct(intent, entry, action)
        from astralpilot.action.authorization import (active_execution_intent,
                                                      enter_authorized_execution,
                                                      exit_authorized_execution)

        previous = active_execution_intent(self)
        enter_authorized_execution(self, effective, token=_GATE_TOKEN)
        try:
            yield effective
        finally:
            exit_authorized_execution(self)
            if previous:
                enter_authorized_execution(self, previous, token=_GATE_TOKEN)

    def _require_target_window_current(self) -> None:
        """底层设备调用前再次核对窗口标题与句柄，堵住授权后前台切换竞态。"""
        from astralpilot.action.authorization import AuthorizationDeniedError, get_gate

        grant = get_gate().current_grant
        if grant is None:
            return
        if self._current_window_hwnd() != grant.window_hwnd:
            raise AuthorizationDeniedError("window_handle_changed_before_input")
        if self._current_window_title() != grant.window_title:
            raise AuthorizationDeniedError("window_title_changed_before_input")

    def _audit_chain_intact(self) -> bool:
        """交付前的审计链实时自检（判定之后、交付之前）。"""
        from astralpilot.action.authorization import get_gate

        return get_gate().audit_intact_now()

    def _record_delivery(self, action: Action, result: ActionResult) -> None:
        from astralpilot.action.authorization import record_delivery

        record_delivery(
            action,
            controller_name=self.name,
            ok=result.ok,
            delivered=result.delivered,
            error=result.error,
            elapsed_ms=result.elapsed_ms,
        )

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
        # 授权与执行必须使用同一份不可被调用方并发改写的动作快照。
        action = copy.deepcopy(action)
        t0 = time.perf_counter()
        gated = self.requires_authorization and action.kind not in (ActionKind.WAIT, ActionKind.NOOP)
        try:
            self._raise_if_cancelled()
            if action.kind is ActionKind.WAIT:
                self._wait(action.wait)
            elif action.kind is ActionKind.NOOP:
                pass
            else:
                if gated:
                    decision = self._authorize(action)
                    if not decision.allowed:
                        return ActionResult(
                            ok=False,
                            action=action,
                            elapsed_ms=(time.perf_counter() - t0) * 1000,
                            error=f"AuthorizationDenied: {decision.reason}",
                            delivered=False,
                        )
                    # 交付前再核一次审计链：判定通过后、真正下发前，审计文件
                    # 被删/被改也要拒绝（否则这一次输入就是无审计输入）。
                    if not self._audit_chain_intact():
                        return ActionResult(
                            ok=False,
                            action=action,
                            elapsed_ms=(time.perf_counter() - t0) * 1000,
                            error="AuthorizationDenied: audit_unavailable",
                            delivered=False,
                        )
                self._enter_authorized_execution(action.intent, _token=_GATE_TOKEN)
                try:
                    self._execute(action)
                finally:
                    self._exit_authorized_execution()
            self._raise_if_cancelled()
            if self.humanize:
                lo, hi = (0.04, 0.11) if action.kind in _MOUSE_KINDS else (0.03, 0.08)
                self._wait(random.uniform(lo, hi))
            result = ActionResult(ok=True, action=action, elapsed_ms=(time.perf_counter() - t0) * 1000)
            if gated:
                self._safe_record_delivery(action, result)
            return result
        except ControllerCancelledError as e:
            result = ActionResult(
                ok=False,
                action=action,
                elapsed_ms=(time.perf_counter() - t0) * 1000,
                error=f"ControllerCancelledError: {e}",
                delivered=False,
            )
            if gated:
                self._safe_record_delivery(action, result)
            return result
        except Exception as e:  # noqa: BLE001
            result = ActionResult(
                ok=False,
                action=action,
                elapsed_ms=(time.perf_counter() - t0) * 1000,
                error=f"{type(e).__name__}: {e}",
                delivered=False,
            )
            if gated:
                self._safe_record_delivery(action, result)
            return result

    def _safe_record_delivery(self, action: Action, result: ActionResult) -> None:
        """审计写入失败必须 fail-closed：立即急停，后续输入全部拒绝。"""
        try:
            self._record_delivery(action, result)
        except Exception:  # noqa: BLE001
            from astralpilot.action.authorization import emergency_stop

            emergency_stop(reason="audit_write_failed")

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
