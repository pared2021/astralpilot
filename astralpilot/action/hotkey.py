"""全局热键：急停与暂停（安全第一）。

用户随时可以按 F12 中止机器人、F11 暂停/继续。热键监听在独立线程，
即使主循环卡死也能触发（通过设置引擎的 stop 标志）。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Callable

from astralpilot.core.logger import get_logger

log = get_logger("hotkey")


@dataclass
class HotkeyState:
    stop: bool = False
    pause: bool = False
    triggered: list[str] = field(default_factory=list)

    def reset(self) -> None:
        self.stop = False
        self.pause = False
        self.triggered.clear()


class HotkeyListener:
    """基于 pynput 的全局热键。不可用时静默降级（不阻塞主流程）。"""

    def __init__(self, stop_key: str = "f12", pause_key: str = "f11",
                 on_stop: Callable[[], None] | None = None,
                 on_pause: Callable[[bool], None] | None = None) -> None:
        self.stop_key = stop_key.lower()
        self.pause_key = pause_key.lower()
        self.on_stop = on_stop
        self.on_pause = on_pause
        self.state = HotkeyState()
        self._listener = None
        self._thread: threading.Thread | None = None
        self.available = False

    def start(self) -> bool:
        try:
            from pynput import keyboard  # type: ignore
        except Exception as e:  # noqa: BLE001
            log.warning("pynput 不可用，全局热键已禁用: %s", e)
            return False
        keymap = {getattr(keyboard.Key, self.stop_key.replace("f1", "f1"), None): "stop"}

        def on_press(key):  # noqa: ANN001, ANN202
            name = ""
            try:
                name = key.name  # type: ignore[attr-defined]
            except AttributeError:
                try:
                    name = key.char or ""  # type: ignore[attr-defined]
                except Exception:  # noqa: BLE001
                    name = ""
            name = str(name).lower()
            if name == self.stop_key:
                self.state.stop = True
                self.state.triggered.append("stop")
                log.warning("热键 %s 触发：急停", self.stop_key)
                if self.on_stop:
                    try:
                        self.on_stop()
                    except Exception:  # noqa: BLE001
                        log.exception("on_stop 回调失败")
            elif name == self.pause_key:
                self.state.pause = not self.state.pause
                self.state.triggered.append("pause" if self.state.pause else "resume")
                log.warning("热键 %s 触发：%s", self.pause_key, "暂停" if self.state.pause else "继续")
                if self.on_pause:
                    try:
                        self.on_pause(self.state.pause)
                    except Exception:  # noqa: BLE001
                        log.exception("on_pause 回调失败")

        try:
            self._listener = keyboard.Listener(on_press=on_press)
            self._listener.daemon = True
            self._listener.start()
            self.available = True
            log.info("全局热键已启动：急停=%s 暂停=%s", self.stop_key, self.pause_key)
            return True
        except Exception as e:  # noqa: BLE001
            log.warning("热键监听启动失败: %s", e)
            self._listener = None
            return False

    def stop(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:  # noqa: BLE001
                pass
            self._listener = None
        self.available = False

    @property
    def should_stop(self) -> bool:
        return self.state.stop

    @property
    def paused(self) -> bool:
        return self.state.pause
