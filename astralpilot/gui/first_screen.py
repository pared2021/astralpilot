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
from PySide6.QtWidgets import (QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                               QMainWindow, QMessageBox, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from astralpilot.core.logger import get_logger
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
        return {
            "screen_id": estimate.primary,
            "confidence": round(float(estimate.confidence), 4),
            "known": bool(estimate.known) and not estimate.is_unknown,
            "sources": sources,
            "candidates": [[str(sid), round(float(score), 4)]
                           for sid, score in (estimate.candidates or [])[:3]],
            "reason": str(estimate.reason or ""),
            "perception_ms": {k: round(float(v), 2) for k, v in (perc.elapsed_ms or {}).items()},
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
        }


# --------------------------------------------------------------------------- #
# 工作线程
# --------------------------------------------------------------------------- #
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

    def __init__(
        self,
        ctx: Any = None,
        *,
        source: Any = None,
        recognizer: Any = None,
        audit_path: Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("星穹领航 AstralPilot · 第一屏")
        self.resize(1180, 720)

        self._ctx = ctx
        self._source = source if source is not None else WindowObservationSource()
        self._recognizer = recognizer if recognizer is not None else SceneRecognizer()
        self._audit_path = Path(audit_path) if audit_path else DEFAULT_AUDIT_PATH
        self._worker: ObservationWorker | None = None
        self._seq = 0
        self._last_result: dict[str, Any] | None = None
        self._stop_requested_at: float | None = None
        self._frozen = False
        self._failed = False
        self._current_task = TASK_ENTRIES[0][0]

        self._build_ui()
        self._set_task_labels(TASK_ENTRIES[0][0])
        self._refresh_authorization_state()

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
        """开始（dry-run）：只读观察，不发送任何输入。"""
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
        self.shot_caption.setText(
            f"{time.strftime('%H:%M:%S')} · {label} · 场景 {scene} · 可信度 {conf:.3f} · "
            f"识别 {elapsed:.1f} ms · 依据 {result.get('reason') or '—'}"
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
        try:
            self._source.close()
        except Exception:  # noqa: BLE001
            pass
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
