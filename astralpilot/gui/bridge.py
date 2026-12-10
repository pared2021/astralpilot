"""事件桥：EventBus / logging -> Qt Signal。

EventBus 的订阅回调在**发布线程**（引擎工作线程）里执行，因此回调中只允许
emit Qt Signal —— Qt 跨线程 Signal 默认 QueuedConnection，控件更新自动落回
GUI 主线程。绝不在回调里直接操作任何 QWidget。
"""

from __future__ import annotations

import logging
from typing import Callable

from PySide6.QtCore import QObject, Signal

from astralpilot.core.logger import Ev, EventBus


class BusBridge(QObject):
    """把 GLOBAL_BUS 上的事件转成 Qt Signal。"""

    frame = Signal(dict)
    screen = Signal(dict)
    action = Signal(dict)
    step = Signal(dict)
    task = Signal(dict)
    engine = Signal(dict)
    alert = Signal(dict)
    log = Signal(dict)
    train = Signal(dict)
    model = Signal(dict)
    control_refused = Signal(dict)

    _MAP: dict[str, str] = {
        Ev.FRAME: "frame", Ev.SCREEN: "screen", Ev.ACTION: "action",
        Ev.STEP: "step", Ev.TASK: "task", Ev.ENGINE: "engine",
        Ev.ALERT: "alert", Ev.LOG: "log", Ev.TRAIN: "train", Ev.MODEL: "model",
        Ev.CONTROL_REFUSED: "control_refused",
    }

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._unsubs: list[Callable[[], None]] = []

    def subscribe_all(self, bus: EventBus) -> None:
        """订阅全部关心的事件；回调体只做 dict 拷贝 + emit。"""
        for ev_name, sig_name in self._MAP.items():
            sig = getattr(self, sig_name)

            def handler(event, _sig=sig) -> None:  # noqa: B023
                data = dict(event.data)
                data["_ts"] = event.ts
                _sig.emit(data)

            self._unsubs.append(bus.subscribe(ev_name, handler))

    def unsubscribe_all(self) -> None:
        for fn in self._unsubs:
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass
        self._unsubs.clear()


class LogBridge(QObject, logging.Handler):
    """把 python logging（astralpilot.*）桥接到 Qt Signal。"""

    message = Signal(str, str)  # (level, formatted)

    def __init__(self, logger_name: str = "astralpilot", parent: QObject | None = None) -> None:
        QObject.__init__(self, parent)
        logging.Handler.__init__(self)
        self.setFormatter(logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
                                            datefmt="%H:%M:%S"))
        self._logger_name = logger_name
        self._attached = False

    def attach(self) -> None:
        if not self._attached:
            logging.getLogger(self._logger_name).addHandler(self)
            self._attached = True

    def detach(self) -> None:
        if self._attached:
            try:
                logging.getLogger(self._logger_name).removeHandler(self)
            except Exception:  # noqa: BLE001
                pass
            self._attached = False

    def emit(self, record: logging.LogRecord) -> None:  # noqa: A003
        try:
            self.message.emit(record.levelname, self.format(record))
        except Exception:  # noqa: BLE001
            self.handleError(record)
