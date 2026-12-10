"""按一下：Win32 真实输入控制器。

安全边界（docs/DISCLAIMER.md）：仅使用用户态 SendInput / pydirectinput，
不读写游戏内存、不注入、不加载内核驱动、不使用 Interception 之类虚拟 HID。

游戏兼容性要点：
- 键盘必须发**扫描码**（KEYEVENTF_SCANCODE），很多 DirectX/Unity 游戏忽略虚拟键码；
- 鼠标用归一化绝对坐标（MOUSEEVENTF_ABSOLUTE | VIRTUALDESK），多屏下更稳；
- 视角转动用相对位移（MOUSEEVENTF_MOVE，不带 ABSOLUTE）；
- 拟人化：贝塞尔轨迹 + 随机延迟 + 像素抖动，避免"毫秒级完全一致"的机器特征。
"""

from __future__ import annotations

import ctypes
import math
import random
from typing import Sequence

from astralpilot.action.base import Controller, _GATE_TOKEN
from astralpilot.core.exceptions import ControllerUnavailableError
from astralpilot.core.logger import get_logger
from astralpilot.core.types import Action, ActionKind

log = get_logger("action.win32")

if hasattr(ctypes, "windll"):
    user32 = ctypes.windll.user32
else:  # pragma: no cover - 非 Windows
    user32 = None

PUL = ctypes.POINTER(ctypes.c_ulong) if user32 else None

# --- SendInput 结构体 --- #
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_WHEEL = 0x0800
KEYEVENTF_SCANCODE = 0x0008
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

SCANCODES: dict[str, int] = {
    "w": 0x11, "a": 0x1E, "s": 0x1F, "d": 0x20, "q": 0x10, "e": 0x12, "r": 0x13,
    "f": 0x21, "g": 0x22, "h": 0x23, "j": 0x24, "k": 0x25, "l": 0x26, "z": 0x2C,
    "x": 0x2D, "c": 0x2E, "v": 0x2F, "b": 0x30, "n": 0x31, "m": 0x32,
    "y": 0x15, "u": 0x16, "i": 0x17, "o": 0x18, "p": 0x19, "t": 0x14,
    "1": 0x02, "2": 0x03, "3": 0x04, "4": 0x05, "5": 0x06, "6": 0x07,
    "7": 0x08, "8": 0x09, "9": 0x0A, "0": 0x0B,
    "esc": 0x01, "escape": 0x01, "tab": 0x0F, "capslock": 0x3A,
    "space": 0x39, "shift": 0x2A, "lshift": 0x2A, "rshift": 0x36,
    "ctrl": 0x1D, "lctrl": 0x1D, "rctrl": 0x1D | 0xE000,
    "alt": 0x38, "lalt": 0x38, "ralt": 0x38 | 0xE000,
    "enter": 0x1C, "return": 0x1C, "backspace": 0x0E,
    "up": 0xC8, "down": 0xD0, "left": 0xCB, "right": 0xCD,
    "f1": 0x3B, "f2": 0x3C, "f3": 0x3D, "f4": 0x3E, "f5": 0x3F, "f6": 0x40,
    "f7": 0x41, "f8": 0x42, "f9": 0x43, "f10": 0x44, "f11": 0x57, "f12": 0x58,
    "home": 0xC7, "end": 0xCF, "pgup": 0xC9, "pgdn": 0xD1, "delete": 0xD3, "insert": 0xD2,
}


def _build_structs():
    if user32 is None:
        return None, None

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", ctypes.c_ulong),
                    ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong), ("dwExtraInfo", PUL)]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort), ("dwFlags", ctypes.c_ulong),
                    ("time", ctypes.c_ulong), ("dwExtraInfo", PUL)]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", ctypes.c_ulong), ("wParamL", ctypes.c_short), ("wParamH", ctypes.c_ushort)]

    class INPUTUNION(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", ctypes.c_ulong), ("union", INPUTUNION)]

    return INPUT, (MOUSEINPUT, KEYBDINPUT)


INPUT_STRUCT, _SUB = _build_structs()


class Win32Controller(Controller):
    """前台输入：SendInput。"""

    name = "win32"

    def __init__(self, humanize: bool = True, jitter_px: int = 2,
                 click_delay: Sequence[float] = (0.04, 0.11),
                 key_delay: Sequence[float] = (0.03, 0.08),
                 move_duration: Sequence[float] = (0.08, 0.22),
                 turn_sensitivity: float = 1.0,
                 require_foreground: bool = False) -> None:
        super().__init__(humanize=humanize, jitter_px=jitter_px)
        if user32 is None or INPUT_STRUCT is None:
            raise ControllerUnavailableError("Win32Controller 只能在 Windows 上使用")
        self.click_delay = tuple(click_delay)
        self.key_delay = tuple(key_delay)
        self.move_duration = tuple(move_duration)
        self.turn_sensitivity = float(turn_sensitivity)
        self.require_foreground = require_foreground
        self._held: set[str] = set()
        self._mouse_held: set[int] = set()
        self._opened = False
        self.stats = {"sent": 0, "errors": 0, "keys": 0, "clicks": 0}

    def _current_window_title(self) -> str | None:
        """授权门禁用：返回当前前台窗口标题；取不到时返回 None（门禁将拒绝）。"""
        if user32 is None:
            return None
        try:
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return None
            length = int(user32.GetWindowTextLengthW(hwnd))
            if length <= 0:
                return None
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            return buffer.value or None
        except Exception:  # noqa: BLE001
            return None

    def _current_window_hwnd(self) -> int | None:
        if user32 is None:
            return None
        try:
            hwnd = user32.GetForegroundWindow()
            return int(hwnd) if hwnd else None
        except Exception:  # noqa: BLE001
            return None

    def open(self) -> None:
        self._opened = True

    def _audit_release(self, detail: str) -> None:
        """释放按键/鼠标属于安全动作：不受门禁拦截，但必须写入审计。"""
        from astralpilot.action.authorization import emergency_stop, record_release

        try:
            record_release(controller_name=self.name, detail=detail)
        except Exception:  # noqa: BLE001
            emergency_stop(reason="audit_write_failed")

    def close(self) -> None:
        """关闭控制器：先物理释放，再写审计。

        顺序不能反：审计写失败若先抛异常，按键会一直按着（角色在游戏里一直跑）。
        """
        self._enter_release(_token=_GATE_TOKEN)
        released = 0
        try:
            # 保险：释放所有仍按住的键，避免游戏里角色一直跑
            for k in list(self._held):
                try:
                    self._key_event(k, up=True)
                    released += 1
                except Exception:  # noqa: BLE001
                    pass
            self._held.clear()
            mouse_up = {
                MOUSEEVENTF_LEFTDOWN: MOUSEEVENTF_LEFTUP,
                MOUSEEVENTF_RIGHTDOWN: MOUSEEVENTF_RIGHTUP,
                MOUSEEVENTF_MIDDLEDOWN: MOUSEEVENTF_MIDDLEUP,
            }
            for flags in list(self._mouse_held):
                try:
                    self._send(self._mouse_input(0, 0, mouse_up[flags]))
                    released += 1
                except Exception:  # noqa: BLE001
                    pass
            self._mouse_held.clear()
        finally:
            self._exit_release()
            self._opened = False
        # 审计放在物理释放之后：写失败只触发急停，不会把按键卡住。
        self._audit_release(f"释放 {released} 个按下状态")

    # ------------------------------------------------------------------ #
    def _assert_release_only(self, inputs) -> None:
        """释放模式只允许 key-up / mouse-up，绝不允许 key-down / mouse-down。"""
        from astralpilot.action.authorization import AuthorizationDeniedError

        for inp in inputs:
            if inp.type == INPUT_MOUSE:
                flags = int(inp.union.mi.dwFlags)
                down = MOUSEEVENTF_LEFTDOWN | MOUSEEVENTF_RIGHTDOWN | MOUSEEVENTF_MIDDLEDOWN
                up = MOUSEEVENTF_LEFTUP | MOUSEEVENTF_RIGHTUP | MOUSEEVENTF_MIDDLEUP
                if flags & down or not flags & up:
                    raise AuthorizationDeniedError("release_mode_only_button_up")
            elif inp.type == INPUT_KEYBOARD:
                if not int(inp.union.ki.dwFlags) & KEYEVENTF_KEYUP:
                    raise AuthorizationDeniedError("release_mode_only_key_up")

    def _send(self, *inputs) -> None:
        self._require_authorized_or_release("_send")
        if self._in_release:
            self._assert_release_only(inputs)
        else:
            self._require_target_window_current()
        arr = (INPUT_STRUCT * len(inputs))(*inputs)
        n = user32.SendInput(len(arr), ctypes.byref(arr), ctypes.sizeof(INPUT_STRUCT))
        if n != len(arr):
            raise OSError(f"SendInput 只发送了 {n}/{len(arr)} 个事件（可能被 UIPI/权限阻止）")

    def _mouse_input(self, dx: int, dy: int, flags: int, data: int = 0):
        mi = _SUB[0](dx=dx, dy=dy, mouseData=data, dwFlags=flags, time=0, dwExtraInfo=None)
        inp = INPUT_STRUCT()
        inp.type = INPUT_MOUSE
        inp.union.mi = mi
        return inp

    def _key_input(self, scan: int, up: bool):
        flags = KEYEVENTF_SCANCODE | (KEYEVENTF_KEYUP if up else 0)
        ki = _SUB[1](wVk=0, wScan=scan & 0xFF, dwFlags=flags, time=0, dwExtraInfo=None)
        if scan & 0xE000:
            ki.dwFlags |= 0x0001  # KEYEVENTF_EXTENDEDKEY
        inp = INPUT_STRUCT()
        inp.type = INPUT_KEYBOARD
        inp.union.ki = ki
        return inp

    def _abs_coords(self, x: int, y: int) -> tuple[int, int]:
        """屏幕绝对坐标 -> SendInput 归一化 0..65535（虚拟桌面）。"""
        vx = user32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
        vy = user32.GetSystemMetrics(77)
        vw = user32.GetSystemMetrics(78) or user32.GetSystemMetrics(0)
        vh = user32.GetSystemMetrics(79) or user32.GetSystemMetrics(1)
        nx = int((x - vx) * 65535 / max(1, vw - 1))
        ny = int((y - vy) * 65535 / max(1, vh - 1))
        return max(0, min(65535, nx)), max(0, min(65535, ny))

    # ------------------------------------------------------------------ #
    def _bezier(self, x0: int, y0: int, x1: int, y1: int, steps: int = 12) -> list[tuple[int, int]]:
        """二次贝塞尔轨迹，避免完美直线移动。"""
        if steps <= 1 or (x0 == x1 and y0 == y1):
            return [(x1, y1)]
        cx = (x0 + x1) / 2 + random.uniform(-40, 40)
        cy = (y0 + y1) / 2 + random.uniform(-40, 40)
        pts = []
        for i in range(1, steps + 1):
            t = i / steps
            mt = 1 - t
            x = mt * mt * x0 + 2 * mt * t * cx + t * t * x1
            y = mt * mt * y0 + 2 * mt * t * cy + t * t * y1
            pts.append((int(round(x)), int(round(y))))
        return pts

    def move_to(self, x: int, y: int, *, precise: bool = False, intent: str = "") -> None:
        """移动鼠标。直连调用必须带 intent（或继承当前已授权动作的 intent）。"""
        if not (self._in_authorized_execute or self._in_release):
            effective = str(intent or "") or self._current_action_intent
            with self._direct_scope(
                effective,
                "move_to",
                Action(ActionKind.MOVE, x=int(x), y=int(y), intent=effective),
            ):
                self._move_to_impl(x, y, precise=precise)
            return
        self._move_to_impl(x, y, precise=precise)

    def _move_to_impl(self, x: int, y: int, *, precise: bool = False) -> None:
        self._raise_if_cancelled()
        if precise:
            # SetCursorPos 绕过 _send，窗口重验必须在这里单独做一次。
            self._require_target_window_current()
            if user32.SetCursorPos(int(x), int(y)):
                return
        if self.humanize:
            cur = ctypes.wintypes.POINT() if hasattr(ctypes, "wintypes") else None
            try:
                import ctypes.wintypes as wt

                p = wt.POINT()
                user32.GetCursorPos(ctypes.byref(p))
                for px, py in self._bezier(p.x, p.y, x, y, steps=random.randint(8, 16)):
                    self._raise_if_cancelled()
                    nx, ny = self._abs_coords(px, py)
                    self._send(self._mouse_input(nx, ny, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK))
                    self._wait(random.uniform(0.004, 0.012))
            except Exception:  # noqa: BLE001
                _ = cur
        self._raise_if_cancelled()
        nx, ny = self._abs_coords(x, y)
        self._send(self._mouse_input(nx, ny, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK))

    def _click_at(self, x: int, y: int, flags_down: int, flags_up: int, clicks: int = 1) -> None:
        self.move_to(x, y)
        self._wait(random.uniform(0.01, 0.04) if self.humanize else 0.0)
        for _ in range(clicks):
            self._raise_if_cancelled()
            self._send(self._mouse_input(0, 0, flags_down))
            self._mouse_held.add(flags_down)
            try:
                self._wait(random.uniform(0.035, 0.085) if self.humanize else 0.005)
            finally:
                if flags_down in self._mouse_held:
                    self._send(self._mouse_input(0, 0, flags_up))
                    self._mouse_held.discard(flags_down)
            if clicks > 1:
                self._wait(random.uniform(0.05, 0.11))
        self.stats["clicks"] += clicks

    def _key_event(self, key: str, up: bool = False) -> None:
        self._require_authorized_or_release("_key_event")
        if self._in_release and not up:
            from astralpilot.action.authorization import AuthorizationDeniedError

            raise AuthorizationDeniedError("release_mode_only_key_up")
        if not self._in_release:
            self._require_target_window_current()
        k = key.lower().strip()
        scan = SCANCODES.get(k)
        if scan is None:
            if len(k) == 1:
                # 未知字符：走 UNICODE 事件
                ki = _SUB[1](wVk=0, wScan=ord(key[0]), dwFlags=KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0),
                             time=0, dwExtraInfo=None)
                inp = INPUT_STRUCT()
                inp.type = INPUT_KEYBOARD
                inp.union.ki = ki
                self._send(inp)
                return
            raise KeyError(f"未知按键: {key}")
        self._send(self._key_input(scan, up))
        self.stats["keys"] += 1

    def _type_text(self, text: str) -> None:
        self._require_authorized_or_release("_type_text")
        for ch in text:
            self._raise_if_cancelled()
            ki = _SUB[1](wVk=0, wScan=ord(ch), dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=None)
            inp = INPUT_STRUCT()
            inp.type = INPUT_KEYBOARD
            inp.union.ki = ki
            self._send(inp)
            ku = _SUB[1](wVk=0, wScan=ord(ch), dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, time=0, dwExtraInfo=None)
            inp2 = INPUT_STRUCT()
            inp2.type = INPUT_KEYBOARD
            inp2.union.ki = ku
            self._send(inp2)
            self._wait(random.uniform(0.03, 0.09) if self.humanize else 0.005)

    # ------------------------------------------------------------------ #
    def _execute(self, action: Action) -> None:  # noqa: C901
        """真实输入的统一执行入口：先过门禁，再把 intent 传给嵌套调用。"""
        intent = str(getattr(action, "intent", "") or "")
        if self._in_authorized_execute or self._in_release:
            self._execute_body(action)
            return
        effective = intent or self._current_action_intent
        with self._direct_scope(effective, "_execute", action):
            self._execute_body(action)

    def _execute_body(self, action: Action) -> None:
        if self.require_foreground:
            fg = user32.GetForegroundWindow()
            if getattr(self, "target_hwnd", None) and int(fg) != int(self.target_hwnd):
                raise PermissionError("游戏窗口不在前台，前台输入模式已拒绝发送")
        k = action.kind
        if k is ActionKind.CLICK:
            x, y = self.to_device(action.x, action.y)
            self._click_at(x, y, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP)
        elif k is ActionKind.RIGHT_CLICK:
            x, y = self.to_device(action.x, action.y)
            self._click_at(x, y, MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP)
        elif k is ActionKind.DOUBLE_CLICK:
            x, y = self.to_device(action.x, action.y)
            self._click_at(x, y, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, clicks=2)
        elif k is ActionKind.DRAG:
            x0, y0 = self.to_device(action.x, action.y)
            x1, y1 = self.to_device(action.x2, action.y2)
            self.move_to(x0, y0)
            self._send(self._mouse_input(0, 0, MOUSEEVENTF_LEFTDOWN))
            self._mouse_held.add(MOUSEEVENTF_LEFTDOWN)
            try:
                steps = max(4, int(action.duration / 0.02))
                for i in range(1, steps + 1):
                    self._raise_if_cancelled()
                    t = i / steps
                    nx, ny = self._abs_coords(int(x0 + (x1 - x0) * t), int(y0 + (y1 - y0) * t))
                    self._send(self._mouse_input(nx, ny, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK))
                    self._wait(action.duration / steps)
            finally:
                if MOUSEEVENTF_LEFTDOWN in self._mouse_held:
                    self._send(self._mouse_input(0, 0, MOUSEEVENTF_LEFTUP))
                    self._mouse_held.discard(MOUSEEVENTF_LEFTDOWN)
        elif k is ActionKind.MOVE:
            # 相对位移（转视角）：不带 ABSOLUTE
            dx = int(round(action.dx * self.turn_sensitivity))
            dy = int(round(action.dy * self.turn_sensitivity))
            if dx or dy:
                self._send(self._mouse_input(dx, dy, MOUSEEVENTF_MOVE))
        elif k is ActionKind.KEY:
            self._key_event(action.key, up=False)
            try:
                self._wait(random.uniform(*self.key_delay) if self.humanize else 0.01)
            finally:
                self._key_event(action.key, up=True)
        elif k is ActionKind.KEY_DOWN:
            if action.key.lower() not in self._held:
                self._key_event(action.key, up=False)
                self._held.add(action.key.lower())
        elif k is ActionKind.KEY_UP:
            if action.key.lower() in self._held:
                self._key_event(action.key, up=True)
                self._held.discard(action.key.lower())
        elif k is ActionKind.HOLD_MOVE:
            dur = min(max(0.0, action.duration), 5.0)
            pressed: list[str] = []
            try:
                for key in action.keys:
                    if key.lower() not in self._held:
                        self._raise_if_cancelled()
                        self._key_event(key, up=False)
                        self._held.add(key.lower())
                        pressed.append(key.lower())
                if action.dx:
                    # 边走边转视角：分成多段小位移，更接近人手
                    segs = max(1, int(dur / 0.12))
                    per = int(round(action.dx * self.turn_sensitivity / segs))
                    for _ in range(segs):
                        self._raise_if_cancelled()
                        self._send(self._mouse_input(per, 0, MOUSEEVENTF_MOVE))
                        self._wait(dur / segs)
                else:
                    self._wait(dur)
            finally:
                for key in pressed:
                    if key in self._held:
                        self._key_event(key, up=True)
                        self._held.discard(key)
        elif k is ActionKind.SCROLL:
            self._send(self._mouse_input(0, 0, MOUSEEVENTF_WHEEL, data=int(action.amount * 120)))
        elif k is ActionKind.TEXT:
            self._type_text(action.text)
        elif k in (ActionKind.WAIT, ActionKind.NOOP):
            pass
        else:
            raise NotImplementedError(f"未实现的动作类型: {k}")
        self.stats["sent"] += 1

    def release_all(self) -> None:
        self.close()
        self._opened = True


class DirectInputController(Win32Controller):
    """键盘走 pydirectinput（对部分反作弊/DirectInput 游戏更兼容），鼠标仍用 SendInput。"""

    name = "directinput"

    def __init__(self, *a, **kw) -> None:
        super().__init__(*a, **kw)
        try:
            import pydirectinput  # type: ignore

            pydirectinput.FAILSAFE = False
            pydirectinput.PAUSE = 0
            self._pdi = pydirectinput
        except Exception as e:  # noqa: BLE001
            raise ControllerUnavailableError(f"pydirectinput 不可用: {e}") from e

    def _key_event(self, key: str, up: bool = False) -> None:
        self._require_authorized_or_release("_key_event")
        if self._in_release and not up:
            from astralpilot.action.authorization import AuthorizationDeniedError

            raise AuthorizationDeniedError("release_mode_only_key_up")
        if not self._in_release:
            self._require_target_window_current()
        k = key.lower().strip()
        try:
            if up:
                self._pdi.keyUp(k)
            else:
                self._pdi.keyDown(k)
            self.stats["keys"] += 1
        except Exception as e:  # noqa: BLE001
            log.debug("pydirectinput 处理 %s 失败(%s)，回退扫描码", key, e)
            super()._key_event(key, up)


class BackgroundController(Controller):
    """后台输入：向游戏窗口投递消息（PostMessage/SendMessage）。

    注意：Unity/DirectX 游戏对后台鼠标消息的支持很差（M7A 与 OneDragon 都记录了这一坑），
    键盘相对可靠。因此本控制器主要用于菜单点击类操作，且默认要求显式开启。
    """

    name = "background"

    WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0201, 0x0202
    WM_RBUTTONDOWN, WM_RBUTTONUP = 0x0204, 0x0205
    WM_MOUSEMOVE = 0x0200
    WM_KEYDOWN, WM_KEYUP = 0x0100, 0x0101
    WM_CHAR = 0x0102
    MK_LBUTTON = 0x0001

    def __init__(self, hwnd: int, humanize: bool = True) -> None:
        super().__init__(humanize=humanize, jitter_px=0)
        if user32 is None:
            raise ControllerUnavailableError("BackgroundController 只能在 Windows 上使用")
        self.hwnd = int(hwnd)
        self._opened = False
        self.stats = {"sent": 0, "errors": 0}

    def _current_window_title(self) -> str | None:
        """授权门禁用：返回目标窗口标题；取不到时返回 None（门禁将拒绝）。"""
        if user32 is None:
            return None
        try:
            length = int(user32.GetWindowTextLengthW(self.hwnd))
            if length <= 0:
                return None
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(self.hwnd, buffer, length + 1)
            return buffer.value or None
        except Exception:  # noqa: BLE001
            return None

    def _current_window_hwnd(self) -> int | None:
        return self.hwnd

    def open(self) -> None:
        if not user32.IsWindow(self.hwnd):
            raise ControllerUnavailableError(f"窗口句柄无效: {self.hwnd}")
        self._opened = True

    @staticmethod
    def _lparam(x: int, y: int) -> int:
        return (int(y) << 16) | (int(x) & 0xFFFF)

    def _post(self, msg: int, wparam: int, lparam: int) -> None:
        self._require_authorized_or_release("_post")
        self._require_target_window_current()
        user32.PostMessageW(self.hwnd, msg, wparam, lparam)
        self.stats["sent"] += 1

    def _execute(self, action: Action) -> None:
        """后台输入的统一执行入口：先过门禁，再把 intent 传给嵌套调用。"""
        intent = str(getattr(action, "intent", "") or "")
        if self._in_authorized_execute or self._in_release:
            self._execute_body(action)
            return
        effective = intent or self._current_action_intent
        with self._direct_scope(effective, "_execute", action):
            self._execute_body(action)

    def _execute_body(self, action: Action) -> None:
        k = action.kind
        if k in (ActionKind.CLICK, ActionKind.RIGHT_CLICK, ActionKind.DOUBLE_CLICK):
            x, y = int(action.x * self.scale), int(action.y * self.scale_y)
            lp = self._lparam(x, y)
            down, up = ((self.WM_LBUTTONDOWN, self.WM_LBUTTONUP) if k is not ActionKind.RIGHT_CLICK
                        else (self.WM_RBUTTONDOWN, self.WM_RBUTTONUP))
            self._post(self.WM_MOUSEMOVE, 0, lp)
            self._post(down, self.MK_LBUTTON if k is not ActionKind.RIGHT_CLICK else 0x0002, lp)
            try:
                self._wait(random.uniform(0.03, 0.07) if self.humanize else 0.01)
            finally:
                self._post(up, 0, lp)
            if k is ActionKind.DOUBLE_CLICK:
                self._wait(0.06)
                self._post(down, self.MK_LBUTTON, lp)
                try:
                    self._wait(random.uniform(0.03, 0.07) if self.humanize else 0.01)
                finally:
                    self._post(up, 0, lp)
        elif k is ActionKind.KEY:
            vk = user32.VkKeyScanW(action.key[0]) & 0xFF if len(action.key) == 1 else SCANCODES.get(action.key.lower(), 0)
            scan = SCANCODES.get(action.key.lower(), vk)
            lp_down = 1 | (scan << 16)
            self._post(self.WM_KEYDOWN, vk, lp_down)
            try:
                self._wait(random.uniform(0.03, 0.07) if self.humanize else 0.01)
            finally:
                self._post(self.WM_KEYUP, vk, lp_down | (1 << 30) | (1 << 31))
        elif k is ActionKind.TEXT:
            for ch in action.text:
                self._raise_if_cancelled()
                self._post(self.WM_CHAR, ord(ch), 0)
        elif k is ActionKind.WAIT:
            self._wait(action.wait)
        elif k in (ActionKind.MOVE, ActionKind.HOLD_MOVE, ActionKind.DRAG, ActionKind.SCROLL):
            raise ControllerUnavailableError(
                f"后台模式不支持 {k.value}：3D 视角/连续按键需要前台输入（这是 Unity 游戏的普遍限制）"
            )
        elif k is ActionKind.NOOP:
            pass
        else:
            raise NotImplementedError(f"未实现的动作类型: {k}")


def is_foreground(hwnd: int) -> bool:
    return bool(user32) and int(user32.GetForegroundWindow()) == int(hwnd)


def cursor_pos() -> tuple[int, int]:
    if user32 is None:
        return (0, 0)
    import ctypes.wintypes as wt

    p = wt.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return int(p.x), int(p.y)


def smooth_turn_distance(angle_deg: float, px_per_deg: float = 6.4) -> int:
    """把角度差换算成鼠标相对位移（大世界转向用）。"""
    return int(round(angle_deg * px_per_deg))


def normalize_angle(a: float) -> float:
    """归一化到 (-180, 180]。"""
    a = math.fmod(a, 360.0)
    return a - 360.0 if a > 180.0 else a
