"""第一屏：单窗口 · 左侧四类任务入口 · 右侧状态与最近一次识别截图 · 底部三个按钮。

成品定义（目标提示词第 1 节）：一条命令起可见 GUI 窗口，第一眼画面就是
「左四入口 / 右状态+最近一次识别截图 / 底三按钮（开始 dry-run、授权执行、急停）」。

安全边界（.qoder/rules/safety-boundary.md，本文件不放宽）：
- 默认 dry-run：只做「读画面 + 识别 + 展示」，**不发送任何真实键鼠输入**；
- 「授权执行」在未获当轮授权时只做提示与留痕，**绝不创建授权**，
  界面上不得出现「已授权」的假象；
- 急停：立刻冻结画面接收并请求停止观察线程/引擎/门禁，报告真实生效耗时；
- 画面源失败（游戏没开、窗口最小化、掉线）必须显示失败原因，不得假装成功。

线程纪律：抓帧与识别在工作线程里跑，结果经 Qt Signal 回到主线程刷新界面。
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QFileDialog, QFrame, QGridLayout, QGroupBox,
                               QHBoxLayout, QLabel, QMainWindow, QMessageBox,
                               QPushButton, QSizePolicy, QVBoxLayout, QWidget)

import cv2

from astralpilot.core.logger import get_logger
from astralpilot.core.types import LOGICAL_H, LOGICAL_W
from astralpilot.gui.utils import bgr_to_qimage

log = get_logger("gui.first_screen")

#: 左侧四类任务入口：(task_id, 中文名, 跑完一遍的判定口径)
TASK_ENTRIES: tuple[tuple[str, str, str], ...] = (
    ("daily", "每日任务", "每日实训内可领奖励全部领取，结束回到世界"),
    ("main_story", "主线推进", "从当前剧情点推进到下一个可交互点，不卡死"),
    ("chest", "宝箱开启", "按清单逐个开启，开启数与清单一致"),
    ("farming", "锄大地", "按给定路线清完指定敌点，计数与路线一致"),
)

#: 第一屏审计日志（与授权门禁的审计链分开：这里记的是「观察与操作」事件）
DEFAULT_AUDIT_PATH = Path("data/logs/first_screen_audit.jsonl")

#: 任务 -> 目标界面关键词（用于判断「当前帧是不是这个任务该出现的界面」）
TASK_SCREEN_KEYWORDS: dict[str, tuple[str, ...]] = {
    "daily": ("daily", "training", "reward", "mail"),
    "main_story": ("story", "dialog", "dialogue", "plot"),
    "chest": ("chest", "treasure"),
    "farming": ("battle", "enemy", "farm", "monster"),
}


class ObservationError(RuntimeError):
    """画面源不可用（游戏没开 / 窗口最小化 / 抓帧失败）。"""


def _sha256_file(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_audit(path: Path, event: str, **fields: Any) -> None:
    """追加一行 JSONL 审计（失败不打断主流程，但必须留痕）。"""
    record = {"ts": round(time.time(), 3), "event": event, **fields}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    except Exception as exc:  # noqa: BLE001
        log.warning("第一屏审计写入失败: %s", exc)


# --------------------------------------------------------------------------- #
# 画面源
# --------------------------------------------------------------------------- #
class WindowObservationSource:
    """只读抓帧：真实游戏窗口。

    找不到窗口 / 窗口最小化 / 抓帧失败都直接抛 ObservationError，
    绝不用合成画面顶替（否则界面会把「没抓到」显示成「识别成功」）。
    """

    def __init__(self, cfg: Any = None) -> None:
        self._cfg = cfg
        self._capture: Any = None

    def grab(self) -> tuple[np.ndarray, str]:
        from astralpilot.capture import build_capture
        from astralpilot.core.config import Config

        cfg = self._cfg or Config.load()
        if self._capture is None:
            capture = build_capture(cfg)
            try:
                capture.open()
            except Exception as exc:  # noqa: BLE001
                raise ObservationError(f"未找到游戏窗口：{exc}") from exc
            self._capture = capture
        try:
            image = self._capture.grab()
        except Exception as exc:  # noqa: BLE001
            raise ObservationError(f"抓帧失败：{type(exc).__name__}: {exc}") from exc
        window = getattr(self._capture, "window", None)
        backend = str(getattr(self._capture, "backend", "") or "")
        label = f"真实游戏窗口「{getattr(window, 'title', '?')}」"
        hwnd = getattr(window, "hwnd", None)
        if hwnd:
            label += f" hwnd={hwnd}"
        if backend:
            label += f" · {backend}"
        return image, label

    def close(self) -> None:
        if self._capture is not None:
            try:
                self._capture.close()
            except Exception:  # noqa: BLE001
                pass
            self._capture = None


# --------------------------------------------------------------------------- #
# 识别
# --------------------------------------------------------------------------- #
class SceneRecognizer:
    """模板 + OCR + 神经网络三路融合，给出当前场景判断。

    未知场景判 unknown（不可识别的界面不能被猜成某个已知界面）。
    """

    def __init__(self, cfg: Any = None) -> None:
        self._cfg = cfg
        self._stack: tuple[Any, Any, Any] | None = None

    def _ensure(self) -> tuple[Any, Any, Any]:
        if self._stack is None:
            from astralpilot.cognition.state import FusionConfig, StateEstimator
            from astralpilot.core.config import Config
            from astralpilot.perception.assets import AssetStore
            from astralpilot.runtime.bootstrap import build_perception, build_screen_graph

            cfg = self._cfg or Config.load()
            graph = build_screen_graph(cfg)
            store = AssetStore(namespaces=("real", "mock"))
            perception = build_perception(cfg, store, graph)
            estimator = StateEstimator(graph, FusionConfig())
            self._stack = (perception, estimator, graph)
        return self._stack

    def graph(self) -> Any:
        return self._ensure()[2]

    def recognize(self, image: np.ndarray, seq: int = 0) -> dict[str, Any]:
        from astralpilot.core.types import Frame

        perception, estimator, _graph = self._ensure()
        frame = Frame(image=image, seq=seq, source="first_screen")
        started = time.perf_counter()
        perc = perception.perceive(frame)
        estimate = estimator.estimate(perc)
        sources = {
            key: round(float(value), 4)
            for key, value in (estimate.sources or {}).items()
            if isinstance(value, (int, float))
        }
        nn = perc.nn
        nn_labels = dict(getattr(nn, "labels_all", {}) or {}) if nn is not None else {}
        nn_top1 = max(nn_labels, key=nn_labels.get) if nn_labels else ""
        nn_top1_prob = round(float(nn_labels.get(nn_top1, 0.0)), 4) if nn_top1 else 0.0
        templates = [
            {
                "template_id": hit.template_id,
                "score": round(float(hit.score), 4),
                "rect": [int(hit.rect.x), int(hit.rect.y), int(hit.rect.w), int(hit.rect.h)],
            }
            for hit in sorted(perc.templates, key=lambda item: -item.score)[:12]
        ]
        ocr_texts = [
            {"text": hit.text, "score": round(float(hit.score), 4)}
            for hit in sorted(perc.texts, key=lambda item: -item.score)[:12]
        ]
        known = bool(estimate.known) and not estimate.is_unknown
        result = {
            "screen_id": estimate.primary,
            "confidence": round(float(estimate.confidence), 4),
            "known": known,
            "sources": sources,
            "candidates": [[str(sid), round(float(score), 4)]
                           for sid, score in (estimate.candidates or [])[:3]],
            "reason": str(estimate.reason or ""),
            "templates": templates,
            "ocr_texts": ocr_texts,
            "nn": {
                "top1": nn_top1,
                "top1_prob": nn_top1_prob,
                "ood_score": round(float(nn.ood_score), 4) if nn is not None else None,
                "known": bool(nn.known) if nn is not None else None,
                "rejected_by": str(getattr(nn, "rejected_by", "") or "") if nn is not None else "",
            },
            "perception_ms": {k: round(float(v), 2) for k, v in (perc.elapsed_ms or {}).items()},
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
        }
        result["rejection_reason"] = "" if known else _rejection_reason(result)
        result["decision_text"] = _describe_decision(result)
        return result


def _rejection_reason(result: dict[str, Any]) -> str:
    """说清楚"为什么拒识"——拒识必须是可复核的，不能只有一个 unknown。"""
    parts: list[str] = []
    nn = result.get("nn") or {}
    if nn.get("rejected_by") == "unknown_class" or nn.get("top1") == "unknown":
        parts.append("模型自己判为 unknown 类")
    if nn.get("known") is False and nn.get("ood_score") is not None:
        parts.append(f"OOD 陌生度 {nn['ood_score']:.3f} 超阈值")
    sources = result.get("sources") or {}
    if not sources.get("template") and not sources.get("ocr"):
        parts.append("模板与文字证据均不足")
    if not parts:
        parts.append(str(result.get("reason") or "证据不足"))
    return "，".join(parts)


def _describe_decision(result: dict[str, Any]) -> str:
    """一句话结论：判成了什么/为什么拒识 + 证据强度。"""
    if result.get("known"):
        sources = result.get("sources") or {}
        bits = [f"{key}={value:.2f}" for key, value in sources.items()
                if isinstance(value, (int, float)) and value > 0]
        head = f"判定 {result.get('screen_id')}（置信 {float(result.get('confidence') or 0):.3f}）"
        return head + ("；证据 " + "，".join(bits) if bits else "")
    return f"拒识（{result.get('rejection_reason') or '证据不足'}）"


def load_image(path: str | Path) -> np.ndarray:
    """读图（支持中文路径）。读不出来就报错，不返回空图。"""
    raw = np.fromfile(str(path), dtype=np.uint8)
    image = cv2.imdecode(raw, cv2.IMREAD_COLOR) if raw.size else None
    if image is None:
        raise ObservationError(f"无法读取图片：{path}")
    return image


def draw_evidence(image: np.ndarray, result: dict[str, Any]) -> np.ndarray:
    """在帧上画出模板命中框与分数：让"识别结果与帧的对应关系"肉眼可复核。"""
    canvas = image.copy()
    height, width = canvas.shape[:2]
    scale_x = width / float(LOGICAL_W)
    scale_y = height / float(LOGICAL_H)
    for hit in result.get("templates") or []:
        x, y, w, h = hit["rect"]
        x1, y1 = int(x * scale_x), int(y * scale_y)
        x2, y2 = int((x + w) * scale_x), int((y + h) * scale_y)
        cv2.rectangle(canvas, (x1, y1), (x2, y2), (0, 220, 0), 2)
        label = f"{hit['template_id']} {hit['score']:.2f}"
        cv2.putText(canvas, label, (x1, max(14, y1 - 5)), cv2.FONT_HERSHEY_SIMPLEX,
                    0.5, (0, 220, 0), 1, cv2.LINE_AA)
    # 图上只画 ASCII 摘要：cv2 的 Hershey 字体画不了中文（会变成乱码）。
    # 完整中文结论在界面下方的说明行里。
    nn = result.get("nn") or {}
    hits = result.get("templates") or []
    summary = (
        f"screen={result.get('screen_id')} known={int(bool(result.get('known')))} "
        f"conf={float(result.get('confidence') or 0):.3f} hits={len(hits)} "
        f"nn={nn.get('top1') or '-'}({float(nn.get('top1_prob') or 0):.2f}) "
        f"ood={nn.get('ood_score') if nn.get('ood_score') is not None else '-'}"
    )
    cv2.rectangle(canvas, (0, 0), (width, 26), (20, 20, 20), -1)
    cv2.putText(canvas, summary[:120], (6, 18), cv2.FONT_HERSHEY_SIMPLEX,
                0.5, (240, 240, 240), 1, cv2.LINE_AA)
    return canvas


# --------------------------------------------------------------------------- #
# 工作线程
# --------------------------------------------------------------------------- #
class TaskDryRunWorker(QThread):
    """任务链 dry-run 线程（合成环境；不触碰任何真实输入控制器）。"""

    finished_ok = Signal(dict)
    failed = Signal(str)

    def __init__(self, task_id: str, runner: Any = None,
                 parent: QThread | None = None) -> None:
        super().__init__(parent)
        self._task_id = task_id
        self._runner = runner

    def run(self) -> None:  # noqa: D102
        runner = self._runner
        if runner is None:
            from astralpilot.gui.task_dryrun import run_task_dryrun

            runner = run_task_dryrun
        try:
            result = runner(self._task_id)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"任务链 dry-run 失败：{type(exc).__name__}: {exc}")
            return
        self.finished_ok.emit(result)


class SingleFrameWorker(QThread):
    """识别单张（导入的）截图：一次识别 -> 发信号。绝不触碰输入控制器。"""

    frameReady = Signal(object, str, dict)
    failed = Signal(str)

    def __init__(self, image: np.ndarray, label: str, recognizer: Any,
                 parent: QThread | None = None) -> None:
        super().__init__(parent)
        self._image = image
        self._label = label
        self._recognizer = recognizer

    def run(self) -> None:  # noqa: D102
        try:
            result = self._recognizer.recognize(self._image, 0)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"识别失败：{type(exc).__name__}: {exc}")
            return
        self.frameReady.emit(self._image, self._label, result)


class ObservationWorker(QThread):
    """只读观察线程：抓帧 -> 识别 -> 发信号。绝不触碰输入控制器。"""

    frameReady = Signal(object, str, dict)
    failed = Signal(str)
    stopped = Signal(float)

    def __init__(self, source: Any, recognizer: Any, interval: float = 0.4,
                 parent: QThread | None = None) -> None:
        super().__init__(parent)
        self._source = source
        self._recognizer = recognizer
        self._interval = float(interval)
        self._stop = threading.Event()

    def request_stop(self) -> None:
        self._stop.set()

    def run(self) -> None:  # noqa: D102
        started = time.perf_counter()
        seq = 0
        while not self._stop.is_set():
            try:
                image, label = self._source.grab()
            except ObservationError as exc:
                self.failed.emit(str(exc))
                break
            except Exception as exc:  # noqa: BLE001
                self.failed.emit(f"画面源异常：{type(exc).__name__}: {exc}")
                break
            if self._stop.is_set():
                break
            try:
                result = self._recognizer.recognize(image, seq)
            except Exception as exc:  # noqa: BLE001
                self.failed.emit(f"识别失败：{type(exc).__name__}: {exc}")
                break
            if self._stop.is_set():
                break
            seq += 1
            self.frameReady.emit(image, label, result)
            if self._stop.wait(self._interval):
                break
        self.stopped.emit((time.perf_counter() - started) * 1000)


# --------------------------------------------------------------------------- #
# 主窗口
# --------------------------------------------------------------------------- #
class FirstScreenWindow(QMainWindow):
    """第一屏窗口。"""

    #: 运行时"拒绝点击"事件（跨线程 → 用 Qt Signal 回到主线程再更新控件）
    controlRefused = Signal(dict)

    def __init__(
        self,
        ctx: Any = None,
        *,
        source: Any = None,
        recognizer: Any = None,
        audit_path: Path | None = None,
        task_runner: Any = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("星穹领航 AstralPilot · 第一屏")
        self.resize(1180, 720)

        self._ctx = ctx
        self._source = source if source is not None else WindowObservationSource()
        self._recognizer = recognizer if recognizer is not None else SceneRecognizer()
        self._task_runner = task_runner
        self._audit_path = Path(audit_path) if audit_path else DEFAULT_AUDIT_PATH
        self._worker: ObservationWorker | None = None
        self._import_worker: SingleFrameWorker | None = None
        self._task_worker: TaskDryRunWorker | None = None
        self._seq = 0
        self._last_result: dict[str, Any] | None = None
        self._stop_requested_at: float | None = None
        self._frozen = False
        self._failed = False
        self._current_task = TASK_ENTRIES[0][0]
        self._refusal_count = 0
        self._refusal_reason = ""

        self._build_ui()
        self._set_task_labels(TASK_ENTRIES[0][0])
        self._refresh_authorization_state()
        # 订阅运行时的"歧义拒绝"事件（真实执行路径上的"没动作"也要在第一屏可见）
        try:
            from astralpilot.core.logger import Ev, GLOBAL_BUS

            self.controlRefused.connect(self._on_control_refused)

            def _on_bus_event(event) -> None:  # noqa: ANN001
                # 回调只允许 emit Qt Signal（事件回调跑在引擎工作线程里）
                self.controlRefused.emit(dict(event.data))

            self._bus_unsub = GLOBAL_BUS.subscribe(Ev.CONTROL_REFUSED, _on_bus_event)
        except Exception:  # noqa: BLE001
            self._bus_unsub = None

    # ------------------------------------------------------------------ #
    # 界面
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        central = QWidget(self)
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        body = QHBoxLayout()
        body.setSpacing(14)
        body.addWidget(self._build_task_panel(), 0)
        body.addLayout(self._build_right_panel(), 1)
        root.addLayout(body, 1)
        root.addLayout(self._build_bottom_bar())

        self.setCentralWidget(central)

    def _build_task_panel(self) -> QFrame:
        panel = QFrame(self)
        panel.setObjectName("taskPanel")
        panel.setFixedWidth(252)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)

        title = QLabel("任务入口", panel)
        title.setStyleSheet("font-size:15px;font-weight:600;")
        layout.addWidget(title)

        self.task_buttons: dict[str, QPushButton] = {}
        self.task_desc = QLabel("", panel)
        self.task_desc.setWordWrap(True)
        self.task_desc.setStyleSheet("color:#9a9aa0;")
        self.task_desc.setMinimumHeight(54)

        for task_id, name, desc in TASK_ENTRIES:
            button = QPushButton(name, panel)
            button.setCheckable(True)
            button.setMinimumHeight(42)
            button.setStyleSheet(
                "QPushButton{text-align:left;padding-left:12px;border-radius:8px;}"
                "QPushButton:checked{background:#1f6feb;color:#ffffff;font-weight:600;}"
            )
            button.clicked.connect(lambda _checked=False, tid=task_id: self._select_task(tid))
            layout.addWidget(button)
            self.task_buttons[task_id] = button

        layout.addWidget(self.task_desc)
        layout.addSpacing(6)
        note = QLabel(
            "默认 dry-run：只读画面与识别，不发送任何键鼠输入。\n"
            "「授权执行」需当轮明确授权（任务/窗口/时段/输入范围/停止条件）。",
            panel,
        )
        note.setWordWrap(True)
        note.setStyleSheet("color:#c8a23a;font-size:11px;")
        layout.addWidget(note)
        layout.addStretch(1)
        # 观察实时窗口入口放在左栏：底栏必须恰好是三个按钮。
        self.btn_observe = QPushButton("观察实时窗口（只读）", panel)
        self.btn_observe.setToolTip("只读观察游戏窗口：显示最近一帧与识别证据，不发送任何输入。")
        self.btn_observe.clicked.connect(self.on_observe)
        layout.addWidget(self.btn_observe)
        # 采集计划入口放在左栏：告诉用户"还缺哪些真实素材、该跑哪条命令"。
        self.btn_plan = QPushButton("采集计划（缺哪些真实素材）", panel)
        self.btn_plan.setToolTip("算出还缺哪些界面的真实模板/真实帧，并给出采集命令（只读分析）。")
        self.btn_plan.clicked.connect(self.on_capture_plan)
        layout.addWidget(self.btn_plan)
        # 导入截图入口放在左栏：底栏必须恰好是三个按钮。
        self.btn_import = QPushButton("导入截图（离线识别）", panel)
        self.btn_import.setToolTip("喂一张真实截图：给出识别结论、模板命中框与拒识原因。")
        self.btn_import.clicked.connect(self.on_import)
        layout.addWidget(self.btn_import)
        # 工作台入口放在左栏（不放底部）：底栏必须恰好是三个按钮。
        self.btn_workspace = QPushButton("打开完整工作台", panel)
        self.btn_workspace.setToolTip("打开十页签工作台（数据集/模型/训练/日志）。")
        self.btn_workspace.clicked.connect(self.on_open_workspace)
        layout.addWidget(self.btn_workspace)
        self.task_buttons[TASK_ENTRIES[0][0]].setChecked(True)
        self.task_desc.setText(TASK_ENTRIES[0][2])
        return panel

    def _build_right_panel(self) -> QVBoxLayout:
        layout = QVBoxLayout()
        layout.setSpacing(12)

        status_box = QGroupBox("当前状态", self)
        grid = QGridLayout(status_box)
        grid.setContentsMargins(14, 12, 14, 12)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(6)

        def key(row: int, text: str) -> QLabel:
            label = QLabel(text, status_box)
            label.setStyleSheet("color:#9a9aa0;")
            grid.addWidget(label, row, 0)
            return label

        def value(row: int, text: str = "—") -> QLabel:
            label = QLabel(text, status_box)
            label.setWordWrap(True)
            grid.addWidget(label, row, 1)
            return label

        key(0, "当前任务")
        self.lb_task = value(0, TASK_ENTRIES[0][1])
        key(1, "运行模式")
        self.lb_mode = value(1, "dry-run（只读观察，不发送键鼠输入）")
        key(2, "授权状态")
        self.lb_auth = value(2, "未授权（真实输入已禁用）")
        key(3, "目标界面")
        self.lb_target = value(3, "—")
        key(4, "画面来源")
        self.lb_source = value(4, "—")
        key(5, "识别场景")
        self.lb_scene = value(5, "—")
        key(6, "可信度")
        self.lb_conf = value(6, "—")
        key(7, "识别耗时")
        self.lb_elapsed = value(7, "—")
        key(8, "状态")
        self.lb_state = value(8, "待机")
        key(9, "急停")
        self.lb_stop = value(9, "—")
        key(10, "任务判定")
        self.lb_verdict = value(10, "—")
        key(11, "后置条件")
        self.lb_conditions = value(11, "—")
        self.lb_conditions.setMinimumHeight(96)
        key(12, "安全拒绝")
        self.lb_refusals = value(12, "0 次（同名控件歧义，未点击）")
        grid.setColumnStretch(1, 1)
        layout.addWidget(status_box)

        shot_box = QGroupBox("最近一次识别截图", self)
        shot_layout = QVBoxLayout(shot_box)
        shot_layout.setContentsMargins(12, 12, 12, 12)
        self.shot = QLabel("尚无识别截图", shot_box)
        self.shot.setAlignment(Qt.AlignCenter)
        self.shot.setMinimumSize(640, 330)
        self.shot.setStyleSheet("background:#101014;border-radius:8px;color:#8a8a8e;")
        self.shot.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        shot_layout.addWidget(self.shot, 1)
        self.shot_caption = QLabel("—", shot_box)
        self.shot_caption.setWordWrap(True)
        self.shot_caption.setStyleSheet("color:#9a9aa0;font-size:11px;")
        shot_layout.addWidget(self.shot_caption)
        layout.addWidget(shot_box, 1)
        return layout

    def _build_bottom_bar(self) -> QHBoxLayout:
        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.btn_start = QPushButton("开始（dry-run）", self)
        self.btn_start.setMinimumHeight(40)
        self.btn_start.setMinimumWidth(132)
        self.btn_start.setStyleSheet(
            "QPushButton{background:#1f6feb;color:#fff;border-radius:8px;font-weight:600;}")
        self.btn_start.clicked.connect(self.on_start)

        self.btn_authorize = QPushButton("授权执行", self)
        self.btn_authorize.setMinimumHeight(40)
        self.btn_authorize.setMinimumWidth(132)
        self.btn_authorize.setStyleSheet("QPushButton{border-radius:8px;}")
        self.btn_authorize.setToolTip("未获当轮授权：真实键鼠输入保持禁用。")
        self.btn_authorize.clicked.connect(self.on_authorize)

        self.btn_stop = QPushButton("急停", self)
        self.btn_stop.setMinimumHeight(40)
        self.btn_stop.setMinimumWidth(132)
        self.btn_stop.setStyleSheet(
            "QPushButton{background:#b3261e;color:#fff;border-radius:8px;font-weight:600;}")
        self.btn_stop.clicked.connect(self.on_emergency_stop)

        bar.addWidget(self.btn_start)
        bar.addWidget(self.btn_authorize)
        bar.addWidget(self.btn_stop)
        bar.addStretch(1)
        self.bottom_bar = bar
        return bar

    # ------------------------------------------------------------------ #
    # 交互
    # ------------------------------------------------------------------ #
    def _set_task_labels(self, task_id: str) -> None:
        names = {tid: name for tid, name, _desc in TASK_ENTRIES}
        descs = {tid: desc for tid, _name, desc in TASK_ENTRIES}
        for tid in self.task_buttons:
            self.task_buttons[tid].setChecked(tid == task_id)
        self.task_desc.setText(descs[task_id])
        self.lb_task.setText(names[task_id])
        self.lb_target.setText(self._target_screens_text(task_id))

    def _select_task(self, task_id: str) -> None:
        self._current_task = task_id
        self._set_task_labels(task_id)
        write_audit(self._audit_path, "task_selected", task=task_id)

    def _target_screens_text(self, task_id: str) -> str:
        """从界面图里找出该任务相关的界面 id（动态推导，不写死）。"""
        keywords = TASK_SCREEN_KEYWORDS.get(task_id, ())
        try:
            graph = self._recognizer.graph()
            ids = [sid for sid in graph.nodes if any(k in sid.lower() for k in keywords)]
        except Exception:  # noqa: BLE001
            ids = []
        return "、".join(sorted(ids)[:6]) if ids else "—"

    def on_start(self) -> None:
        """开始（dry-run）：在**合成环境**里跑一遍当前任务链，给出后置条件判定。

        诚实口径：这是模拟环境（合成画面 + mock 控制器），验证任务链逻辑与判定口径，
        **不是**真实游戏里的任务完成；界面与审计都标注 environment=synthetic。
        """
        if self._task_worker is not None and self._task_worker.isRunning():
            self._set_state("任务链运行中（dry-run）")
            return
        self._set_state("任务链运行中（dry-run，合成环境）")
        self.lb_verdict.setText("运行中…")
        self.lb_conditions.setText("—")
        write_audit(self._audit_path, "dry_run_task_started", task=self._current_task,
                    environment="synthetic", real_input=False)
        worker = TaskDryRunWorker(self._current_task, self._task_runner, parent=self)
        worker.finished_ok.connect(self._on_task_result)
        worker.failed.connect(self._on_failed)
        self._task_worker = worker
        worker.start()

    def on_observe(self) -> None:
        """观察实时窗口：只读抓帧 + 识别，不发送任何输入。"""
        if self._worker is not None and self._worker.isRunning():
            self._set_state("观察中（dry-run）")
            return
        self._frozen = False
        self._failed = False
        self._seq = 0
        self._set_state("观察中（dry-run）")
        write_audit(self._audit_path, "dry_run_started", task=self._current_task,
                    mode="dry_run", real_input=False)
        worker = ObservationWorker(self._source, self._recognizer, parent=self)
        worker.frameReady.connect(self._on_frame)
        worker.failed.connect(self._on_failed)
        worker.stopped.connect(self._on_worker_stopped)
        self._worker = worker
        worker.start()

    def _on_task_result(self, result: dict[str, Any]) -> None:
        """展示任务链判定：结论 + 逐条后置条件 + 未达成项。"""
        verdict = str(result.get("verdict") or "未通过")
        ok = bool(result.get("verdict_ok"))
        self.lb_verdict.setText(
            f"{verdict}（{result.get('status')}，{result.get('steps_done')} 步，"
            f"{result.get('elapsed_ms')} ms，{result.get('environment')}）"
        )
        # 标记用 ASCII：[OK]/[NG]。勾叉字符（U+2713）在部分字体环境里没有字形，
        # 界面上会显示成方框；ASCII 在任何环境都能渲染。
        lines: list[str] = []
        for condition in result.get("conditions") or []:
            mark = "[OK]" if condition.get("passed") else "[NG]"
            value = condition.get("value")
            suffix = "" if value is None else f"：{value}"
            lines.append(f"{mark} {condition.get('name')}{suffix}")
        for item in result.get("unmet") or []:
            lines.append(f"[NG] {item}")
        self.lb_conditions.setText("\n".join(lines) or "—")
        self._refresh_refusals(result)
        self._set_state("任务链已结束（dry-run，合成环境）")
        write_audit(
            self._audit_path, "dry_run_task",
            task=str(result.get("task_id") or self._current_task),
            verdict=verdict, verdict_ok=ok,
            status=str(result.get("status") or ""),
            message=str(result.get("message") or ""),
            steps_done=result.get("steps_done"), steps_total=result.get("steps_total"),
            elapsed_ms=result.get("elapsed_ms"),
            conditions=[{"key": c.get("key"), "name": c.get("name"), "passed": c.get("passed")}
                        for c in (result.get("conditions") or [])],
            unmet=list(result.get("unmet") or []),
            metrics=result.get("metrics") or {},
            environment="synthetic", real_input=False,
        )

    def on_import(self) -> None:
        """导入一张真实截图做离线识别（只读，不碰游戏，不发输入）。"""
        path, _selected = QFileDialog.getOpenFileName(
            self, "导入截图（离线识别）", "", "图片 (*.png *.jpg *.jpeg *.bmp)")
        if not path:
            return
        self.import_frame(path)

    def import_frame(self, path: str | Path) -> None:
        """导入截图并识别：结果、命中框、拒识原因都要能复核。"""
        path = Path(path)
        try:
            image = load_image(path)
        except ObservationError as exc:
            self._failed = True
            self._set_state(f"失败：{exc}")
            write_audit(self._audit_path, "import_failed", image_path=str(path), error=str(exc))
            return
        self._frozen = False
        self._failed = False
        self._set_state("识别导入截图…")
        digest = _sha256_file(path)
        label = f"导入截图 {path.name}"
        worker = SingleFrameWorker(image, label, self._recognizer, parent=self)
        worker.frameReady.connect(
            lambda img, lab, res: self._on_imported(img, lab, res, str(path), digest))
        worker.failed.connect(self._on_failed)
        self._import_worker = worker
        worker.start()

    def _on_imported(self, image: np.ndarray, label: str, result: dict[str, Any],
                     path: str, digest: str) -> None:
        """展示导入帧的识别证据：命中框 + 结论 + 拒识原因。"""
        canvas = draw_evidence(image, result)
        pixmap = QPixmap.fromImage(bgr_to_qimage(canvas))
        self.shot.setPixmap(pixmap.scaled(
            self.shot.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self._last_result = result
        decision = str(result.get("decision_text") or "")
        scene = str(result.get("screen_id") or "unknown")
        self.lb_source.setText(label)
        self.lb_scene.setText(scene if result.get("known") else f"{scene}（拒识）")
        self.lb_conf.setText(f"{float(result.get('confidence') or 0):.3f}")
        self.lb_elapsed.setText(f"{float(result.get('elapsed_ms') or 0):.1f} ms")
        self._set_state("已识别导入截图（离线，只读）")
        hits = result.get("templates") or []
        nn = result.get("nn") or {}
        self.shot_caption.setText(
            f"{time.strftime('%H:%M:%S')} · {decision} · 模板命中 {len(hits)} 个 · "
            f"NN top1 {nn.get('top1') or '—'}({nn.get('top1_prob') or 0:.2f}) · "
            f"OOD {nn.get('ood_score') if nn.get('ood_score') is not None else '—'} · "
            f"sha256 {digest[:12]}"
        )
        write_audit(
            self._audit_path, "imported_frame", image_path=path, sha256=digest,
            screen_id=scene, known=bool(result.get("known")),
            confidence=float(result.get("confidence") or 0),
            decision=decision,
            rejection_reason=str(result.get("rejection_reason") or ""),
            template_hits=[hit["template_id"] for hit in hits],
            nn_top1=str(nn.get("top1") or ""),
            nn_ood_score=nn.get("ood_score"),
            real_input=False,
        )

    def on_capture_plan(self, out_dir: str | Path | None = None) -> None:
        """算出真实素材缺口并给出采集命令（只读分析，不连游戏、不发输入）。

        这是把"补语料"这件需要用户配合的事变成一条命令的关键：
        不用用户自己去猜该采哪些界面。
        """
        from astralpilot.perception.capture_plan import build_plan, render_plan_text

        try:
            plan = build_plan()
        except Exception as exc:  # noqa: BLE001
            self._set_state(f"采集计划失败：{type(exc).__name__}: {exc}")
            return
        # 输出目录可指定：默认仍是仓库内的 round08 目录（GUI 按钮行为不变），
        # 但测试必须写到临时目录 —— 否则跑一次全量回归就会改写**已入库**的
        # real_capture_plan.json / real_capture_checklist.generated.json
        # （只差 generated_at），把工作树弄脏，让同步契约的“推送后工作树干净”
        # 在结构上无法满足。
        out_dir = Path(out_dir) if out_dir is not None else Path("data/reports/round08")
        out_dir.mkdir(parents=True, exist_ok=True)
        plan_path = out_dir / "real_capture_plan.json"
        checklist_path = out_dir / "real_capture_checklist.generated.json"
        plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        checklist_path.write_text(json.dumps(plan["checklist"], ensure_ascii=False, indent=2),
                                  encoding="utf-8")
        summary = plan["summary"]
        self._set_state(
            f"缺真实素材的界面：{summary['screens_needing_capture']}/{summary['screens_total']}"
            f"（真实模板 {summary['real_template_files_total']} 张，真实帧 "
            f"{summary['captured_frames_total']} 帧）"
        )
        write_audit(self._audit_path, "capture_plan", **summary)
        commands = (
            f"python scripts/capture_real_checklist.py --checklist {checklist_path.as_posix()} "
            f"--out-dir data/real_frames/round08_capture\n"
            f"（采集完成后按界面逐个导入：python scripts/import_historical_real_frames.py "
            f"--source-report <采集报告> --source-dir data/real_frames/round08_capture "
            f"--out-dir data/real_frames/round08_capture --out-report "
            f"data/reports/round08/import_report.json --label <界面> --session-label round08_capture）"
        )
        QMessageBox.information(
            self, "真实素材采集计划",
            render_plan_text(plan, limit=12) + "\n\n采集命令（只读截图，不操作游戏）：\n" + commands,
        )

    def on_authorize(self) -> None:
        """授权执行：未获当轮授权时只提示，不创建授权。"""
        from astralpilot.action.authorization import get_gate

        state = get_gate().state()
        if state.get("authorized"):
            grant = state.get("grant") or {}
            write_audit(self._audit_path, "authorization_checked", authorized=True,
                        task=grant.get("task"), window=grant.get("window_title"))
            QMessageBox.information(
                self, "授权执行",
                f"当前授权：\n任务：{grant.get('task')}\n窗口：{grant.get('window_title')}\n"
                f"时段：{grant.get('not_before')} ~ {grant.get('not_after')}\n"
                f"输入范围：{grant.get('allowed_intents')}\n"
                f"不可逆放行：{grant.get('allow_irreversible')}\n"
                "提示：第一屏只跑 dry-run，真实执行需在授权有效期内由执行链路发起。",
            )
            return
        write_audit(self._audit_path, "authorization_requested", authorized=False,
                    task=self._current_task,
                    required=["task", "window", "time_window", "input_scope", "stop_conditions"])
        QMessageBox.warning(
            self, "授权执行（未授权）",
            "真实键鼠输入当前未获授权，因此保持禁用。\n\n"
            "按 .qoder/rules/safety-boundary.md，启用真实输入必须在当轮写明：\n"
            "1) 任务；2) 窗口（标题 + 句柄）；3) 时段；4) 输入范围（intent 白名单）；\n"
            "5) 停止条件；6) 完整审计日志；7) 1 秒内急停；8) 回滚方式。\n\n"
            "本次点击已写入审计日志，没有创建任何授权。",
        )

    def on_emergency_stop(self) -> None:
        """急停：立刻冻结画面接收，并请求停止观察线程 / 引擎 / 门禁。"""
        self._stop_requested_at = time.perf_counter()
        self._frozen = True
        self._set_state("急停中…")
        self.lb_stop.setText("急停已发出，等待确认")
        write_audit(self._audit_path, "emergency_stop_requested", task=self._current_task)

        worker = self._worker
        running = worker is not None and worker.isRunning()
        if running:
            worker.request_stop()
        try:
            from astralpilot.action.authorization import emergency_stop

            emergency_stop(reason="first_screen_emergency_stop")
        except Exception as exc:  # noqa: BLE001
            log.warning("急停写入门禁审计失败: %s", exc)
        if not running:
            # 没有运行中的观察线程：立刻如实回报生效耗时，不留"等待确认"。
            latency = (time.perf_counter() - self._stop_requested_at) * 1000
            self.lb_stop.setText(f"急停生效，耗时 {latency:.0f} ms（无运行中的观察线程）")
            self._set_state("已急停")
            write_audit(self._audit_path, "emergency_stopped", latency_ms=round(latency, 2),
                        worker_running=False)
        ctx = self._ctx
        engine = getattr(ctx, "engine", None) if ctx is not None else None
        if engine is not None:
            try:
                engine.request_stop()
            except Exception:  # noqa: BLE001
                pass

    def on_open_workspace(self) -> None:
        """打开完整工作台（十页签）。"""
        try:
            from astralpilot.gui.app import create_app

            ctx = self._ctx
            if ctx is None:
                from astralpilot.gui.context import GuiContext

                ctx = GuiContext()
                self._ctx = ctx
            _app, window = create_app(ctx)
            window.show()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "打开工作台失败", f"{type(exc).__name__}: {exc}")

    # ------------------------------------------------------------------ #
    # 槽函数
    # ------------------------------------------------------------------ #
    def _on_frame(self, image: np.ndarray, label: str, result: dict[str, Any]) -> None:
        self._refresh_refusals()
        if self._frozen:
            return
        self._last_result = result
        self._seq += 1
        pixmap = QPixmap.fromImage(bgr_to_qimage(image))
        self.shot.setPixmap(pixmap.scaled(
            self.shot.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        scene = str(result.get("screen_id") or "unknown")
        conf = float(result.get("confidence") or 0.0)
        known = bool(result.get("known"))
        elapsed = float(result.get("elapsed_ms") or 0.0)
        self.lb_source.setText(label)
        self.lb_scene.setText(scene if known else f"{scene}（未知/拒识）")
        self.lb_conf.setText(f"{conf:.3f}")
        self.lb_elapsed.setText(f"{elapsed:.1f} ms")
        self.lb_state.setText("观察中（dry-run）")
        decision = str(result.get("decision_text") or "")
        self.shot_caption.setText(
            f"{time.strftime('%H:%M:%S')} · {label} · {decision or ('场景 ' + scene)} · "
            f"可信度 {conf:.3f} · 识别 {elapsed:.1f} ms · 依据 {result.get('reason') or '—'}"
        )
        write_audit(self._audit_path, "dry_run_frame", task=self._current_task,
                    source=label, screen_id=scene, confidence=conf, known=known,
                    elapsed_ms=elapsed)

    def _on_failed(self, message: str) -> None:
        if self._frozen:
            return
        # 记住失败：线程结束的 stopped 信号不得把失败原因覆盖成"待机"。
        self._failed = True
        self._set_state(f"失败：{message}")
        self.lb_source.setText("—")
        self.lb_scene.setText("—")
        # 顺序要紧：QLabel.setPixmap 会清空文字，setText 会清空图，先图后字。
        self.shot.setPixmap(QPixmap())
        self.shot.setText("无画面（失败）")
        self.shot_caption.setText(f"{time.strftime('%H:%M:%S')} · 失败：{message}")
        write_audit(self._audit_path, "dry_run_failed", task=self._current_task, error=message)

    def _on_worker_stopped(self, duration_ms: float) -> None:
        if self._stop_requested_at is not None:
            latency = (time.perf_counter() - self._stop_requested_at) * 1000
            self.lb_stop.setText(f"急停生效，耗时 {latency:.0f} ms")
            self._set_state("已急停")
            write_audit(self._audit_path, "emergency_stopped", latency_ms=round(latency, 2),
                        worker_ms=round(duration_ms, 2))
        elif not self._failed:
            self._set_state("待机")

    # ------------------------------------------------------------------ #
    def _set_state(self, text: str) -> None:
        self.lb_state.setText(text)

    def _on_control_refused(self, data: dict[str, Any]) -> None:
        """运行时事件（可能来自工作线程）→ 只更新计数，不碰其它状态。"""
        count = int(data.get("refusals") or 0)
        reason = str(data.get("last_reason") or "")
        if count <= 0:
            return
        self._refusal_count = count
        self._refusal_reason = reason
        if reason:
            self.lb_refusals.setText(f"{count} 次（同名控件歧义，未点击）\n{reason}")
        else:
            self.lb_refusals.setText(f"{count} 次（同名控件歧义，未点击）")
        write_audit(self._audit_path, "control_refused", refusals=count, reason=reason,
                    screen_id=str(data.get("screen_id") or ""),
                    task_id=str(data.get("task_id") or ""),
                    keywords=list(data.get("keywords") or []),
                    candidate_count=int(data.get("candidate_count") or 0),
                    candidate_rects=list(data.get("candidate_rects") or []),
                    expected_rects=list(data.get("expected_rects") or []))

    def _refresh_refusals(self, result: dict | None = None) -> None:
        """安全侧计数：同名控件歧义而**拒绝点击**的次数（硬线相关，必须让用户看见）。

        计数是**每任务**的（挂在 TaskContext 上），这里保留本窗口最后一次看到的值。
        """
        if result is not None:
            count = int(result.get("ambiguity_refusals") or 0)
            reason = str(result.get("ambiguity_last_reason") or "")
            self._refusal_count = count
            self._refusal_reason = reason
        else:
            count = int(self._refusal_count)
            reason = self._refusal_reason
        if count <= 0:
            self.lb_refusals.setText("0 次（同名控件歧义，未点击）")
        else:
            self.lb_refusals.setText(f"{count} 次（同名控件歧义，未点击）\n{reason}")

    def _refresh_authorization_state(self) -> None:
        try:
            from astralpilot.action.authorization import get_gate

            state = get_gate().state()
        except Exception:  # noqa: BLE001
            state = {}
        if state.get("authorized"):
            grant = state.get("grant") or {}
            self.lb_auth.setText(f"已授权：{grant.get('task')} / {grant.get('window_title')}")
        else:
            reason = "未授权（真实输入已禁用）"
            if state.get("audit_failed"):
                reason = "未授权（审计异常，已 fail-closed）"
            elif state.get("stopped"):
                reason = "未授权（急停生效中）"
            self.lb_auth.setText(reason)

    def closeEvent(self, event) -> None:  # noqa: ANN001, N802
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.request_stop()
            worker.wait(3000)
        import_worker = self._import_worker
        if import_worker is not None and import_worker.isRunning():
            import_worker.wait(3000)
        task_worker = self._task_worker
        if task_worker is not None and task_worker.isRunning():
            task_worker.wait(3000)
        try:
            self._source.close()
        except Exception:  # noqa: BLE001
            pass
        unsub = getattr(self, "_bus_unsub", None)
        if unsub is not None:
            try:
                unsub()
            except Exception:  # noqa: BLE001
                pass
            self._bus_unsub = None
        super().closeEvent(event)


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #
def create_first_screen(ctx: Any = None, **kwargs: Any) -> tuple[Any, FirstScreenWindow]:
    """创建 QApplication 与第一屏窗口。"""
    from astralpilot.gui.app import prepare_qapplication

    app = prepare_qapplication()
    window = FirstScreenWindow(ctx, **kwargs)
    return app, window


def run_first_screen(ctx: Any = None) -> int:
    """阻塞运行第一屏（一条命令的落点）。"""
    app, window = create_first_screen(ctx)
    window.show()
    return app.exec()
