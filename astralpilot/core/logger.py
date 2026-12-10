"""日志与事件总线。"""

from __future__ import annotations

import logging
import sys
import threading
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any, Callable


def setup_logger(name: str = "astralpilot", level: int = logging.INFO, log_file: str | None = None) -> logging.Logger:
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger
    logger.setLevel(level)
    logger.propagate = False

    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)-22s | %(message)s", datefmt="%H:%M:%S"
    )
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    logger.addHandler(sh)

    if log_file:
        from pathlib import Path

        try:
            Path(log_file).parent.mkdir(parents=True, exist_ok=True)
            fh = logging.FileHandler(log_file, encoding="utf-8")
            fh.setFormatter(
                logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s")
            )
            logger.addHandler(fh)
        except OSError:
            pass  # 日志目录不可写时不应阻断主流程
    return logger


def get_logger(suffix: str = "") -> logging.Logger:
    name = f"astralpilot.{suffix}" if suffix else "astralpilot"
    return logging.getLogger(name)


# --------------------------------------------------------------------------- #
# 事件总线：解耦 runtime 与 GUI（GUI 只订阅，不反向依赖）
# --------------------------------------------------------------------------- #
@dataclass
class Event:
    name: str
    data: dict[str, Any] = field(default_factory=dict)
    ts: float = field(default_factory=lambda: __import__("time").time())


class EventBus:
    """线程安全的发布订阅。GUI 通过 Qt Signal 桥接，避免跨线程直接操作控件。"""

    def __init__(self, history: int = 2000) -> None:
        self._subs: dict[str, list[Callable[[Event], None]]] = defaultdict(list)
        self._lock = threading.RLock()
        self.history: deque[Event] = deque(maxlen=history)

    def subscribe(self, name: str, handler: Callable[[Event], None]) -> Callable[[], None]:
        with self._lock:
            self._subs[name].append(handler)

        def unsubscribe() -> None:
            with self._lock:
                if handler in self._subs.get(name, []):
                    self._subs[name].remove(handler)

        return unsubscribe

    def publish(self, name: str, **data: Any) -> None:
        ev = Event(name=name, data=data)
        self.history.append(ev)
        with self._lock:
            handlers = list(self._subs.get(name, [])) + list(self._subs.get("*", []))
        for h in handlers:
            try:
                h(ev)
            except Exception:  # noqa: BLE001 - 订阅者异常不能拖垮主循环
                logging.getLogger("astralpilot.bus").exception("event handler failed: %s", name)

    def recent(self, n: int = 50, name: str | None = None) -> list[Event]:
        items = list(self.history)
        if name:
            items = [e for e in items if e.name == name]
        return items[-n:]


# 常用事件名常量
class Ev:
    FRAME = "frame"  # data: seq, ts, thumbnail_ready
    PERCEPTION = "perception"  # data: templates, texts, elapsed_ms
    SCREEN = "screen"  # data: screen_id, confidence, known, sources
    ACTION = "action"  # data: describe, reason, ok
    STEP = "step"  # data: StepRecord.to_dict()
    TASK = "task"  # data: task_id, status, percent, message
    LOG = "log"  # data: level, message
    TRAIN = "train"  # data: epoch, loss, acc
    CONTROL_REFUSED = "control_refused"  # data: refusals, last_reason, screen_id, task_id
    ALERT = "alert"  # data: level, message
    ENGINE = "engine"  # data: state (idle/running/paused/stopped)
    MODEL = "model"  # data: version, ready, classes


GLOBAL_BUS = EventBus()
