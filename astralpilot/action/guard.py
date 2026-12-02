"""人类在场守卫：机器人绝不和人抢控制权。

三条硬规则：
1. **游戏不在前台 => 不发送任何输入**（前台输入模式下，向别的窗口发键鼠是灾难）；
2. **检测到真人物理输入 => 立即让出**：释放所有按住的键、中止当前轨迹，
   并在一段静默期（grace）内保持让出，直到人停止操作；
3. **锁屏/会话切换 => 让出**（此时 GetCursorPos 等 API 行为异常，继续操作毫无意义）。

实现要点：区分"人"和"机器人自己"不能靠 pynput 监听（低级钩子会同时看到注入事件），
必须读钩子结构体里的注入标志位：
- MSLLHOOKSTRUCT.flags 的 bit0 = LLMHF_INJECTED（SendInput 注入）
- KBDLLHOOKSTRUCT.flags 的 bit4 = LLKHF_INJECTED
物理输入这两个位为 0。这是唯一可靠的判据。
"""

from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from typing import Callable

from astralpilot.core.logger import get_logger

log = get_logger("guard")

if hasattr(ctypes, "windll"):
    # 独立 DLL 实例，避免其他模块的 ctypes 签名覆盖这里的指针宽度。
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
else:  # pragma: no cover
    user32 = None
    kernel32 = None

WH_MOUSE_LL = 14
WH_KEYBOARD_LL = 13
WM_INPUTLANGCHANGE = 0x0051
LLMHF_INJECTED = 0x00000001
LLMHF_LOWER_IL_INJECTED = 0x00000002
LLKHF_INJECTED = 0x00000010
SM_REMOTESESSION = 0x1000
WM_QUIT = 0x0012
PM_NOREMOVE = 0x0000

# LONG_PTR / UINT_PTR，不能用 Win64 上仍为 32 位的 c_long。
LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
HHOOK = ctypes.c_void_p
HINSTANCE = ctypes.c_void_p
HOOKPROC = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(
    LRESULT, ctypes.c_int, WPARAM, LPARAM,
)


def _configure_winapi() -> None:
    signatures = (
        (user32.SetWindowsHookExW, [ctypes.c_int, HOOKPROC, HINSTANCE, wintypes.DWORD], HHOOK),
        (user32.CallNextHookEx, [HHOOK, ctypes.c_int, WPARAM, LPARAM], LRESULT),
        (user32.UnhookWindowsHookEx, [HHOOK], wintypes.BOOL),
        (user32.PeekMessageW,
         [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT],
         wintypes.BOOL),
        (user32.GetMessageW,
         [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT], wintypes.BOOL),
        (user32.TranslateMessage, [ctypes.POINTER(wintypes.MSG)], wintypes.BOOL),
        (user32.DispatchMessageW, [ctypes.POINTER(wintypes.MSG)], LRESULT),
        (user32.PostThreadMessageW, [wintypes.DWORD, wintypes.UINT, WPARAM, LPARAM], wintypes.BOOL),
        (user32.GetForegroundWindow, [], wintypes.HWND),
        (kernel32.GetCurrentThreadId, [], wintypes.DWORD),
        (kernel32.GetModuleHandleW, [wintypes.LPCWSTR], HINSTANCE),
    )
    for function, args, result in signatures:
        function.argtypes = args
        function.restype = result


if user32 is not None:
    _configure_winapi()


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", _POINT),
        ("mouseData", ctypes.c_ulong),
        ("flags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", WPARAM),
    ]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", ctypes.c_ulong),
        ("scanCode", ctypes.c_ulong),
        ("flags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", WPARAM),
    ]


@dataclass
class GuardStats:
    human_events: int = 0
    injected_ignored: int = 0
    yields: int = 0
    last_human_at: float = 0.0
    last_reason: str = ""
    started_at: float = 0.0

    def to_dict(self) -> dict:
        return {
            "human_events": self.human_events,
            "injected_ignored": self.injected_ignored,
            "yields": self.yields,
            "seconds_since_human": round(time.time() - self.last_human_at, 2) if self.last_human_at else None,
            "last_reason": self.last_reason,
        }


class HumanPresenceGuard:
    """监听物理输入并决定机器人此刻能否行动。"""

    _START_TIMEOUT = 5.0
    _STOP_TIMEOUT = 2.0

    def __init__(
        self,
        grace_seconds: float = 2.5,
        require_foreground: bool = True,
        on_human: Callable[[], None] | None = None,
    ) -> None:
        self.grace_seconds = float(grace_seconds)
        self.require_foreground = bool(require_foreground)
        self.on_human = on_human
        self.stats = GuardStats()
        self._hooks: list[int] = []
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._native_thread_id: int | None = None
        # new 保留未启动时的纯逻辑检测；尝试启动后必须有健康的 worker 才放行。
        self._state = "new"
        self._lock = threading.RLock()
        self._target_hwnd: int | None = None
        self.enabled = True
        self._cb_mouse = None
        self._cb_kb = None

    # ------------------------------------------------------------------ #
    def bind_target(self, hwnd: int | None) -> None:
        self._target_hwnd = int(hwnd) if hwnd else None

    @property
    def target_hwnd(self) -> int | None:
        return self._target_hwnd

    def _running_locked(self) -> bool:
        return (self._state == "running" and not self._stop.is_set()
                and self._thread is not None and self._thread.is_alive())

    def _reap_locked(self, worker: threading.Thread) -> None:
        # join 超时或从钩子回调 stop 时，必须保留仍活动的线程及回调强引用。
        if self._thread is worker and not worker.is_alive():
            self._thread = None
            self._native_thread_id = None
            self._hooks.clear()
            self._cb_mouse = self._cb_kb = None
            if self._state == "stopping":
                self._state = "stopped"

    def _request_stop_locked(self) -> None:
        self._stop.set()
        if self._native_thread_id is not None and self._thread is not None and self._thread.is_alive():
            try:
                if not user32.PostThreadMessageW(self._native_thread_id, WM_QUIT, 0, 0):
                    log.warning("守卫退出消息发送失败，保留 worker 引用等待退出")
            except Exception:  # noqa: BLE001
                log.exception("守卫退出消息发送失败")

    def start(self) -> bool:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                if self._state != "starting":
                    # bootstrap 和 engine 会重复 start；不能重装健康 worker 的钩子。
                    return self._running_locked()
            else:
                if self._thread is not None:
                    self._reap_locked(self._thread)
                self._state = "starting"
                self._stop = threading.Event()
                self._ready = threading.Event()
                if user32 is None or kernel32 is None:
                    self._state = "failed"
                    self._ready.set()
                    log.warning("非 Windows 平台，人类在场守卫不可用")
                    return False
                try:
                    self._thread = threading.Thread(
                        target=self._run, name="human-presence-guard", daemon=True,
                    )
                    self._thread.start()
                except Exception:  # noqa: BLE001
                    self._state = "failed"
                    self._request_stop_locked()
                    self._ready.set()
                    if self._thread is not None:
                        self._reap_locked(self._thread)
                    log.exception("守卫线程启动失败")
                    return False
            worker, ready = self._thread, self._ready

        # 等待时不持锁：worker、并发 stop 和其他 start 均可推进。
        if not ready.wait(timeout=self._START_TIMEOUT):
            with self._lock:
                if self._thread is worker:
                    self._state = "failed"
                    self._request_stop_locked()
            log.warning("守卫启动超时，禁止发送输入")
        with self._lock:
            started = self._thread is worker and self._running_locked()
        if not started:
            if worker is not threading.current_thread():
                worker.join(timeout=self._STOP_TIMEOUT)
            with self._lock:
                self._reap_locked(worker)
        return started

    def _make_proc(self, is_mouse: bool):
        def proc(n_code: int, w_param: int, l_param: int) -> int:
            try:
                if n_code >= 0:
                    self._observe(is_mouse, l_param)
                return user32.CallNextHookEx(None, n_code, w_param, l_param)
            except Exception:  # noqa: BLE001 - ctypes 回调不能向 Win32 抛出异常
                with self._lock:
                    self._state = "failed"
                    self._request_stop_locked()
                log.exception("守卫钩子回调失败")
                return 0

        return HOOKPROC(proc)

    def _run(self) -> None:
        try:
            _configure_winapi()
            msg = wintypes.MSG()
            # PeekMessage 即使返回 0（无消息），也已在当前 worker 创建消息队列。
            user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_NOREMOVE)
            with self._lock:
                self._native_thread_id = int(kernel32.GetCurrentThreadId())
                if not self._native_thread_id:
                    raise OSError("GetCurrentThreadId 返回空线程 ID")
                if self._stop.is_set():
                    return
            module = kernel32.GetModuleHandleW(None)
            if not module:
                raise OSError("GetModuleHandleW 返回空句柄")
            self._cb_mouse = self._make_proc(True)
            self._cb_kb = self._make_proc(False)
            for kind, callback in ((WH_MOUSE_LL, self._cb_mouse), (WH_KEYBOARD_LL, self._cb_kb)):
                if self._stop.is_set():
                    return
                hook = user32.SetWindowsHookExW(kind, callback, module, 0)
                if not hook:
                    raise OSError(f"SetWindowsHookExW({kind}) 返回空句柄")
                self._hooks.append(hook)
            with self._lock:
                if self._stop.is_set():
                    return
                self._state = "running"
                self.stats.started_at = time.time()
                self._ready.set()
            log.info("人类在场守卫已启动：grace=%.1fs require_foreground=%s",
                     self.grace_seconds, self.require_foreground)
            while not self._stop.is_set():
                result = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if result == -1:
                    raise OSError("GetMessageW 失败")
                if result == 0:
                    break
                if self._stop.is_set():
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:  # noqa: BLE001
            with self._lock:
                self._state = "failed"
            log.exception("人类在场守卫 worker 失败，禁止发送输入")
        finally:
            with self._lock:
                if self._state != "failed":
                    self._state = "stopped" if self._stop.is_set() else "failed"
            # 包括部分安装失败；安装和卸载始终在同一个 worker 中完成。
            for hook in reversed(self._hooks):
                try:
                    if not user32.UnhookWindowsHookEx(hook):
                        raise OSError("UnhookWindowsHookEx 失败")
                except Exception:  # noqa: BLE001
                    with self._lock:
                        self._state = "failed"
                    log.exception("守卫卸钩失败")
            with self._lock:
                self._native_thread_id = None
                # 失败也必须唤醒 start，且只能在部分钩子已清理之后唤醒。
                self._ready.set()

    def stop(self) -> None:
        with self._lock:
            if self._state != "failed":
                self._state = "stopping"
            self._request_stop_locked()
            worker = self._thread
            if worker is None:
                if self._state != "failed":
                    self._state = "stopped"
                return
        if worker is not threading.current_thread():
            worker.join(timeout=self._STOP_TIMEOUT)
        with self._lock:
            self._reap_locked(worker)

    # ------------------------------------------------------------------ #
    def _observe(self, is_mouse: bool, l_param: int) -> None:
        injected = False
        try:
            if is_mouse:
                st = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                injected = bool(st.flags & (LLMHF_INJECTED | LLMHF_LOWER_IL_INJECTED))
            else:
                st = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                injected = bool(st.flags & LLKHF_INJECTED)
        except Exception:  # noqa: BLE001
            return
        with self._lock:
            if injected:
                self.stats.injected_ignored += 1
                return
            self.stats.human_events += 1
            self.stats.last_human_at = time.time()
        if self.on_human:
            try:
                self.on_human()
            except Exception:  # noqa: BLE001
                log.exception("on_human 回调失败")

    def note_human(self, reason: str = "manual") -> None:
        """供 GUI/热键等"非钩子"通道上报人类活动。"""
        with self._lock:
            self.stats.human_events += 1
            self.stats.last_human_at = time.time()
            self.stats.last_reason = reason

    # ------------------------------------------------------------------ #
    @property
    def human_active(self) -> bool:
        with self._lock:
            if not self.stats.last_human_at:
                return False
            return (time.time() - self.stats.last_human_at) < self.grace_seconds

    def game_in_foreground(self) -> bool:
        if not self.require_foreground or not self._target_hwnd:
            return True
        try:
            return int(user32.GetForegroundWindow() or 0) == int(self._target_hwnd)
        except Exception:  # noqa: BLE001
            return False

    def session_locked(self) -> bool:
        """锁屏/远程会话切换检测：前台窗口为空通常意味着桌面被锁。"""
        try:
            # HWND restype 为指针时，NULL 返回 None 而不是整数 0。
            return not user32.GetForegroundWindow()
        except Exception:  # noqa: BLE001
            return True

    def can_act(self) -> tuple[bool, str]:
        """机器人此刻能否发送输入。返回 (能否, 原因)。"""
        if not self.enabled:
            return True, "guard disabled"
        with self._lock:
            if self._state != "new" and not self._running_locked():
                self.stats.yields += 1
                self.stats.last_reason = "guard unavailable"
                return False, "人类在场守卫未就绪/已停止，禁止发送输入"
        if self.session_locked():
            self.stats.yields += 1
            self.stats.last_reason = "session locked"
            return False, "会话已锁定/无前台窗口"
        if self.human_active:
            self.stats.yields += 1
            self.stats.last_reason = "human active"
            return False, f"检测到真人操作，让出 {self.grace_seconds:.1f}s"
        if not self.game_in_foreground():
            self.stats.yields += 1
            self.stats.last_reason = "game not foreground"
            return False, "游戏窗口不在前台"
        return True, ""

    def report(self) -> dict:
        return {"enabled": self.enabled, "grace_seconds": self.grace_seconds,
                "require_foreground": self.require_foreground,
                "human_active": self.human_active,
                "game_in_foreground": self.game_in_foreground(),
                **self.stats.to_dict()}
