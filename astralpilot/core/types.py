"""核心数据契约。

所有模块（capture / perception / cognition / action / memory / gui）只通过这里定义的类型通信。
坐标统一使用 **逻辑坐标系 1920x1080**（借鉴 March7thAssistant 的做法）：
真实像素 X = 逻辑 X * Frame.scale，真实像素 Y = 逻辑 Y * Frame.scale_y。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterable

import cv2
import numpy as np

LOGICAL_W = 1920
LOGICAL_H = 1080


# --------------------------------------------------------------------------- #
# 几何
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Rect:
    """逻辑坐标系下的矩形。"""

    x: int
    y: int
    w: int
    h: int

    # -- 派生属性 -- #
    @property
    def x2(self) -> int:
        return self.x + self.w

    @property
    def y2(self) -> int:
        return self.y + self.h

    @property
    def cx(self) -> int:
        return self.x + self.w // 2

    @property
    def cy(self) -> int:
        return self.y + self.h // 2

    @property
    def area(self) -> int:
        return max(0, self.w) * max(0, self.h)

    @property
    def center(self) -> tuple[int, int]:
        return self.cx, self.cy

    # -- 构造 -- #
    @classmethod
    def from_xyxy(cls, x0: int, y0: int, x1: int, y1: int) -> "Rect":
        return cls(int(x0), int(y0), int(x1 - x0), int(y1 - y0))

    @classmethod
    def from_ratio(cls, x0: float, y0: float, x1: float, y1: float) -> "Rect":
        """用相对整幅画面的比例构造，完全分辨率无关（借鉴 StarRailCopilot Region.sub_region）。"""
        return cls.from_xyxy(
            round(x0 * LOGICAL_W), round(y0 * LOGICAL_H), round(x1 * LOGICAL_W), round(y1 * LOGICAL_H)
        )

    @classmethod
    def full(cls) -> "Rect":
        return cls(0, 0, LOGICAL_W, LOGICAL_H)

    # -- 运算 -- #
    def scaled(self, factor: float) -> "Rect":
        return Rect(round(self.x * factor), round(self.y * factor), round(self.w * factor), round(self.h * factor))

    def inset(self, dx: int, dy: int) -> "Rect":
        """向外扩张（负值向内收缩），用于 search 区域。"""
        return Rect(self.x - dx, self.y - dy, self.w + 2 * dx, self.h + 2 * dy).clamped()

    def clamped(self, w: int = LOGICAL_W, h: int = LOGICAL_H) -> "Rect":
        x0 = max(0, min(self.x, w - 1))
        y0 = max(0, min(self.y, h - 1))
        x1 = max(x0 + 1, min(self.x2, w))
        y1 = max(y0 + 1, min(self.y2, h))
        return Rect(x0, y0, x1 - x0, y1 - y0)

    def contains(self, x: float, y: float) -> bool:
        return self.x <= x < self.x2 and self.y <= y < self.y2

    def iou(self, other: "Rect") -> float:
        ix0, iy0 = max(self.x, other.x), max(self.y, other.y)
        ix1, iy1 = min(self.x2, other.x2), min(self.y2, other.y2)
        iw, ih = max(0, ix1 - ix0), max(0, iy1 - iy0)
        inter = iw * ih
        union = self.area + other.area - inter
        return inter / union if union else 0.0

    def as_tuple(self) -> tuple[int, int, int, int]:
        return self.x, self.y, self.w, self.h

    def as_xyxy(self) -> tuple[int, int, int, int]:
        return self.x, self.y, self.x2, self.y2

    def crop(self, image: np.ndarray) -> np.ndarray:
        """从 **逻辑尺寸** 图像中裁剪。"""
        return image[self.y : self.y2, self.x : self.x2]


# --------------------------------------------------------------------------- #
# 拍一张
# --------------------------------------------------------------------------- #
@dataclass
class Frame:
    """一帧截图。image 为 BGR、真实像素尺寸；logical 为缩放到 1920x1080 的版本（懒加载缓存）。"""

    image: np.ndarray
    seq: int = 0
    timestamp: float = field(default_factory=time.time)
    source: str = "unknown"
    meta: dict[str, Any] = field(default_factory=dict)
    _logical: np.ndarray | None = field(default=None, repr=False, compare=False)

    @property
    def height(self) -> int:
        return int(self.image.shape[0])

    @property
    def width(self) -> int:
        return int(self.image.shape[1])

    @property
    def scale(self) -> float:
        """真实像素 -> 逻辑坐标 的缩放系数（logical * scale = real）。"""
        return self.width / LOGICAL_W

    @property
    def scale_y(self) -> float:
        """真实像素 -> 逻辑坐标的 Y 轴缩放系数。"""
        return self.height / LOGICAL_H

    @property
    def logical(self) -> np.ndarray:
        """统一缩放到 1920x1080 的画面，所有识别都在此空间进行。"""
        if self._logical is None:
            if (self.width, self.height) == (LOGICAL_W, LOGICAL_H):
                self._logical = self.image
            else:
                self._logical = cv2.resize(
                    self.image, (LOGICAL_W, LOGICAL_H), interpolation=cv2.INTER_AREA
                )
        return self._logical

    def to_real(self, lx: float, ly: float) -> tuple[int, int]:
        return int(round(lx * self.scale)), int(round(ly * self.scale_y))

    def to_logical(self, rx: float, ry: float) -> tuple[float, float]:
        return rx / self.scale, ry / self.scale_y

    def clone(self) -> "Frame":
        return Frame(self.image.copy(), self.seq, self.timestamp, self.source, dict(self.meta))

    @property
    def key(self) -> str:
        """用于识别结果缓存的帧指纹。"""
        return f"{self.source}:{self.seq}:{self.timestamp:.4f}"


# --------------------------------------------------------------------------- #
# 认一认
# --------------------------------------------------------------------------- #
class MatchMethod(str, Enum):
    TEMPLATE = "template"
    FEATURE = "feature"
    COLOR = "color"
    NN_DETECT = "nn_detect"


@dataclass
class TemplateHit:
    template_id: str
    rect: Rect  # 逻辑坐标
    score: float
    method: MatchMethod = MatchMethod.TEMPLATE

    @property
    def center(self) -> tuple[int, int]:
        return self.rect.center


@dataclass
class OcrHit:
    text: str
    rect: Rect  # 逻辑坐标
    score: float = 1.0

    @property
    def center(self) -> tuple[int, int]:
        return self.rect.center


@dataclass
class NnPrediction:
    """神经网络对整帧的判断（多标签）。"""

    labels: dict[str, float] = field(default_factory=dict)  # screen_id -> 概率
    embedding: np.ndarray | None = None
    ood_score: float = 0.0  # 越大越"陌生"
    known: bool = True  # False 表示拒识（未见过的界面）
    elapsed_ms: float = 0.0
    model_version: str = ""

    @property
    def top(self) -> tuple[str, float]:
        if not self.labels:
            return ("unknown", 0.0)
        k = max(self.labels, key=lambda i: self.labels[i])
        return k, self.labels[k]


@dataclass
class Perception:
    """一帧的全部识别结果。"""

    frame: Frame
    templates: list[TemplateHit] = field(default_factory=list)
    texts: list[OcrHit] = field(default_factory=list)
    nn: NnPrediction | None = None
    elapsed_ms: dict[str, float] = field(default_factory=dict)

    @property
    def seq(self) -> int:
        return self.frame.seq

    def find(self, template_id: str, min_score: float = 0.0) -> TemplateHit | None:
        best = None
        for hit in self.templates:
            if hit.template_id == template_id and hit.score >= min_score:
                if best is None or hit.score > best.score:
                    best = hit
        return best

    def find_all(self, template_id: str, min_score: float = 0.0) -> list[TemplateHit]:
        out = [h for h in self.templates if h.template_id == template_id and h.score >= min_score]
        return sorted(out, key=lambda h: -h.score)

    def text_contains(self, keyword: str) -> OcrHit | None:
        for hit in self.texts:
            if keyword in hit.text:
                return hit
        return None

    def texts_joined(self) -> str:
        return " ".join(h.text for h in self.texts)

    def total_ms(self) -> float:
        return sum(self.elapsed_ms.values())


# --------------------------------------------------------------------------- #
# 想一想
# --------------------------------------------------------------------------- #
@dataclass
class ScreenEstimate:
    """对"当前在哪个界面"的融合判断。"""

    screen_id: str
    confidence: float
    known: bool = True
    sources: dict[str, float] = field(default_factory=dict)  # {'template':0.93,'ocr':0.6,'nn':0.81}
    labels: dict[str, float] = field(default_factory=dict)  # 多标签概率
    candidates: list[tuple[str, float]] = field(default_factory=list)
    reason: str = ""

    @property
    def is_unknown(self) -> bool:
        return (not self.known) or self.screen_id in ("", "unknown")

    @property
    def overlays(self) -> list[tuple[str, float]]:
        return [tuple(x) for x in (self.sources.get("overlays") or [])]

    @property
    def primary(self) -> str:
        """叠加层优先的主界面：弹窗/断线遮挡时，"我在哪"的答案应该是弹窗本身。

        这与游戏的真实语义一致（此时能点的只有弹窗上的按钮），也是与合成环境
        真值 screen_id 对齐的口径，用于指标统计与 Q-learning 的状态键。
        """
        ov = self.overlays
        if ov:
            return str(max(ov, key=lambda x: x[1])[0])
        return self.screen_id


@dataclass
class Decision:
    """决策层输出：要做什么、为什么。"""

    action: "Action"
    screen_id: str
    confidence: float
    reason: str = ""
    source: str = "rule"  # rule | policy | nn | human | fallback
    task_id: str = ""
    alternatives: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- #
# 按一下
# --------------------------------------------------------------------------- #
class ActionKind(str, Enum):
    CLICK = "click"
    RIGHT_CLICK = "right_click"
    DOUBLE_CLICK = "double_click"
    DRAG = "drag"
    MOVE = "move"
    KEY = "key"  # 单击一个按键
    KEY_DOWN = "key_down"
    KEY_UP = "key_up"
    HOLD_MOVE = "hold_move"  # 按住方向键同时转视角（大世界行走）
    SCROLL = "scroll"
    TEXT = "text"
    WAIT = "wait"
    NOOP = "noop"


@dataclass
class Action:
    """一次输入模拟。坐标为逻辑坐标，由 Controller 负责换算到真实屏幕。"""

    kind: ActionKind
    x: int = 0
    y: int = 0
    x2: int = 0
    y2: int = 0
    key: str = ""
    keys: list[str] = field(default_factory=list)
    text: str = ""
    duration: float = 0.0  # HOLD_MOVE / DRAG 的持续时间（秒）
    amount: int = 0  # SCROLL 的刻度
    dx: int = 0  # 鼠标相对位移（转视角）
    dy: int = 0
    wait: float = 0.0  # WAIT 时长
    reason: str = ""
    intent: str = ""  # 授权门禁用：动作意图标签；真实输入必须显式标注，否则一律拒绝

    # -- 便捷构造 -- #
    # 注意：工厂方法名**不能**与字段同名。此前 `key()` / `wait()` 与字段 `key` / `wait`
    # 同名，类体内后定义的 staticmethod 覆盖了字段默认值，导致每个 Action 实例的
    # a.key / a.wait 变成函数对象（JSON 序列化与 time.sleep 都会炸）。
    @staticmethod
    def click(x: int, y: int, reason: str = "") -> "Action":
        return Action(ActionKind.CLICK, x=int(x), y=int(y), reason=reason)

    @staticmethod
    def click_rect(rect: Rect, reason: str = "") -> "Action":
        return Action(ActionKind.CLICK, x=rect.cx, y=rect.cy, reason=reason)

    @staticmethod
    def press(k: str, reason: str = "") -> "Action":
        return Action(ActionKind.KEY, key=k, reason=reason)

    @staticmethod
    def wait_for(seconds: float, reason: str = "") -> "Action":
        return Action(ActionKind.WAIT, wait=float(seconds), reason=reason)

    @staticmethod
    def noop(reason: str = "") -> "Action":
        return Action(ActionKind.NOOP, reason=reason)

    @staticmethod
    def drag(x: int, y: int, x2: int, y2: int, duration: float = 0.3, reason: str = "") -> "Action":
        return Action(ActionKind.DRAG, x=x, y=y, x2=x2, y2=y2, duration=duration, reason=reason)

    @staticmethod
    def turn(dx: int, dy: int = 0, reason: str = "") -> "Action":
        return Action(ActionKind.MOVE, dx=dx, dy=dy, reason=reason)

    @staticmethod
    def hold_move(keys: Iterable[str], duration: float, dx: int = 0, reason: str = "") -> "Action":
        return Action(ActionKind.HOLD_MOVE, keys=list(keys), duration=duration, dx=dx, reason=reason)

    def describe(self) -> str:
        k = self.kind.value
        if self.kind in (ActionKind.CLICK, ActionKind.RIGHT_CLICK, ActionKind.DOUBLE_CLICK):
            return f"{k}({self.x},{self.y})"
        if self.kind is ActionKind.KEY:
            return f"key({self.key})"
        if self.kind is ActionKind.HOLD_MOVE:
            return f"hold({''.join(self.keys)},{self.duration:.2f}s,dx={self.dx})"
        if self.kind is ActionKind.MOVE:
            return f"turn(dx={self.dx},dy={self.dy})"
        if self.kind is ActionKind.WAIT:
            return f"wait({self.wait:.2f}s)"
        if self.kind is ActionKind.DRAG:
            return f"drag({self.x},{self.y}->{self.x2},{self.y2})"
        return k

    def to_dict(self) -> dict[str, Any]:
        d = {"kind": self.kind.value, "reason": self.reason}
        for f in ("x", "y", "x2", "y2", "key", "text", "duration", "amount", "dx", "dy", "wait"):
            v = getattr(self, f)
            if v not in (0, "", 0.0):
                d[f] = v
        if self.keys:
            d["keys"] = self.keys
        return d


@dataclass
class ActionResult:
    ok: bool
    action: Action
    elapsed_ms: float = 0.0
    error: str = ""
    delivered: bool = True  # 是否真的下发到了设备/环境


# --------------------------------------------------------------------------- #
# 自我迭代
# --------------------------------------------------------------------------- #
@dataclass
class StepRecord:
    """一次完整的 拍-认-想-按 循环，用于日志、回放与经验提取。"""

    index: int
    timestamp: float
    screen_id: str
    confidence: float
    known: bool
    action: Action
    result: ActionResult | None = None
    reward: float = 0.0
    task_id: str = ""
    decision_source: str = ""
    reason: str = ""
    elapsed_ms: dict[str, float] = field(default_factory=dict)
    frame_path: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "timestamp": self.timestamp,
            "screen_id": self.screen_id,
            "confidence": round(self.confidence, 4),
            "known": self.known,
            "action": self.action.describe(),
            "action_detail": self.action.to_dict(),
            "ok": bool(self.result.ok) if self.result else None,
            "reward": round(self.reward, 4),
            "task_id": self.task_id,
            "decision_source": self.decision_source,
            "reason": self.reason,
            "elapsed_ms": {k: round(v, 2) for k, v in self.elapsed_ms.items()},
            "frame_path": self.frame_path,
        }


@dataclass
class Experience:
    """(状态, 动作, 奖励, 后继状态) 四元组 —— 自我迭代的原料。"""

    screen_id: str
    action_key: str
    reward: float
    next_screen_id: str
    confidence: float
    known: bool
    task_id: str = ""
    source: str = ""  # rule | policy | human
    label: str = ""  # 人工/伪标签修正后的正确 screen_id
    label_kind: str = ""  # pseudo | human | rule
    frame_path: str = ""
    embedding: list[float] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)
    meta: dict[str, Any] = field(default_factory=dict)


# --------------------------------------------------------------------------- #
# 任务
# --------------------------------------------------------------------------- #
class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"
    PAUSED = "paused"


@dataclass
class TaskProgress:
    task_id: str
    status: TaskStatus = TaskStatus.PENDING
    percent: float = 0.0
    message: str = ""
    steps_done: int = 0
    steps_total: int = 0
    started_at: float = 0.0
    finished_at: float = 0.0
    error: str = ""
    metrics: dict[str, Any] = field(default_factory=dict)

    @property
    def elapsed(self) -> float:
        end = self.finished_at or time.time()
        return (end - self.started_at) if self.started_at else 0.0
