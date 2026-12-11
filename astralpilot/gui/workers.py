"""后台工作线程：所有耗时操作（引擎栈构建、run_task、自我迭代、模型信息）都在
QThread 里执行，主线程只做 UI。工作线程内不触碰任何 QWidget，只 emit Signal。
"""

from __future__ import annotations

import hashlib
import json
import math
import threading
from pathlib import Path
from typing import Any, Sequence

from PySide6.QtCore import QThread, Signal

from astralpilot.gui.context import GuiContext


OFFLINE_TASK_IDS = ("daily", "main_story", "chest", "farming")
MOCK_TASK_SCENARIOS = {task_id: task_id for task_id in OFFLINE_TASK_IDS}


class ChecklistCaptureWorker(QThread):
    """只读采集一张完整游戏画面，不创建输入控制器。"""

    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, out_dir: str | Path, label: str, note: str = "", parent: Any = None) -> None:
        super().__init__(parent)
        self.out_dir = str(out_dir)
        self.label = label
        self.note = note

    def run(self) -> None:
        try:
            from scripts.capture_real_frame import capture_window

            report = capture_window(self.out_dir, self.label, self.note)
            self.done.emit(report)
        except Exception as e:  # noqa: BLE001 - 采集失败必须回到 GUI
            self.failed.emit(f"{type(e).__name__}: {e}")


class TargetCaptureWorker(QThread):
    """有界只读采集指定真实界面；不创建输入控制器。"""

    done = Signal(dict)
    progress = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        cfg: Any,
        out_dir: str | Path,
        label: str,
        max_attempts: int = 6,
        interval_seconds: float = 2.0,
        static_frame_limit: int = 3,
        background: bool = True,
        reuse_engine: bool = True,
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.out_dir = str(out_dir)
        self.reuse_engine = bool(reuse_engine)
        self.label = label
        self.max_attempts = int(max_attempts)
        self.interval_seconds = float(interval_seconds)
        self.static_frame_limit = int(static_frame_limit)
        self.background = bool(background)
        self._stop_event = threading.Event()

    def request_stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        try:
            from scripts.capture_real_target import capture_target

            report, exit_code = capture_target(
                self.out_dir,
                label=self.label,
                max_attempts=self.max_attempts,
                interval_seconds=self.interval_seconds,
                static_frame_limit=self.static_frame_limit,
                background=self.background,
                cfg=self.cfg,
                stop_event=self._stop_event,
                progress_callback=self.progress.emit,
                reuse_engine=self.reuse_engine,
            )
            self.done.emit({"report": report, "exit_code": exit_code})
        except Exception as exc:  # noqa: BLE001 - 采集失败必须回到 GUI
            self.failed.emit(f"{type(exc).__name__}: {exc}")


def run_candidate_audit_queue(
    cfg: Any,
    capture_report_path: str | Path,
    *,
    label: str,
    audit_report_path: str | Path,
    queue_dir: str | Path,
) -> dict[str, Any]:
    from scripts.audit_real_corpus_candidates import audit_corpus_manifests
    from scripts.capture_real_checklist import write_report
    from scripts.queue_real_corpus_candidates import queue_real_corpus_candidates
    from scripts.verify_real_mode import RealPerceptionRunner

    report = json.loads(Path(capture_report_path).read_text(encoding="utf-8"))
    capture = report.get("capture") if isinstance(report, dict) else None
    if not isinstance(capture, dict) or capture.get("source_kind") != "window_capture":
        raise ValueError("目标采集 capture 必须来自真实窗口截图")
    manifest_path = Path(str(capture.get("manifest_path") or ""))
    if not manifest_path.is_file():
        raise FileNotFoundError(f"目标采集 corpus manifest 不存在：{manifest_path}")
    runner = RealPerceptionRunner("assets/templates", "auto")
    audit = audit_corpus_manifests(
        [manifest_path],
        labels=[label],
        perceive_fn=lambda frame, _assets_root, _device: runner.perceive(frame),
    )
    write_report(Path(audit_report_path), audit)
    queue_result = None
    queue_error = ""
    try:
        queue_result = queue_real_corpus_candidates(
            audit_report_path,
            queue_dir,
            labels=[label],
        )
    except ValueError as exc:
        if "候选" not in str(exc):
            raise
        queue_error = str(exc)
    return {
        "audit": audit,
        "queue": queue_result,
        "queue_error": queue_error,
        "audit_report": str(audit_report_path),
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "dataset_imported": False,
        "model_trained": False,
    }


class CandidateAuditQueueWorker(QThread):
    """审计刚捕获的真实 corpus，并将 strong 候选加入人工复核队列。"""

    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        cfg: Any,
        capture_report_path: str | Path,
        *,
        label: str,
        audit_report_path: str | Path,
        queue_dir: str | Path,
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.capture_report_path = str(capture_report_path)
        self.label = label
        self.audit_report_path = str(audit_report_path)
        self.queue_dir = str(queue_dir)

    def run(self) -> None:
        try:
            result = run_candidate_audit_queue(
                self.cfg,
                self.capture_report_path,
                label=self.label,
                audit_report_path=self.audit_report_path,
                queue_dir=self.queue_dir,
            )
            self.done.emit(result)
        except Exception as exc:  # noqa: BLE001 - 审计失败必须回到 GUI
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class TargetImportPreflightWorker(QThread):
    """只读校验目标导入，不写 corpus、JSONL、dataset 或报告。"""

    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        source_report_path: str | Path,
        *,
        label: str,
        corpus_dir: str | Path,
        jsonl_path: str | Path,
        dataset_dir: str | Path,
        out_report_path: str | Path,
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self.source_report_path = str(source_report_path)
        self.label = label
        self.corpus_dir = str(corpus_dir)
        self.jsonl_path = str(jsonl_path)
        self.dataset_dir = str(dataset_dir)
        self.out_report_path = str(out_report_path)

    def run(self) -> None:
        try:
            from scripts.import_target_capture_report import preflight_target_import

            result = preflight_target_import(
                self.source_report_path,
                label=self.label,
                corpus_dir=self.corpus_dir,
                jsonl_path=self.jsonl_path,
                dataset_dir=self.dataset_dir,
                out_report_path=self.out_report_path,
            )
            self.done.emit(result)
        except Exception as exc:  # noqa: BLE001 - 预检失败必须回到 GUI
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class TargetImportWorker(QThread):
    """校验只读目标捕获报告并发布语料、JSONL 和训练集。"""

    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        source_report_path: str | Path,
        *,
        label: str,
        corpus_dir: str | Path,
        jsonl_path: str | Path,
        dataset_dir: str | Path,
        out_report_path: str | Path,
        note: str = "",
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self.source_report_path = str(source_report_path)
        self.label = label
        self.corpus_dir = str(corpus_dir)
        self.jsonl_path = str(jsonl_path)
        self.dataset_dir = str(dataset_dir)
        self.out_report_path = str(out_report_path)
        self.note = note

    def run(self) -> None:
        try:
            from scripts.import_target_capture_report import import_target_capture_report

            result = import_target_capture_report(
                self.source_report_path,
                label=self.label,
                corpus_dir=self.corpus_dir,
                jsonl_path=self.jsonl_path,
                dataset_dir=self.dataset_dir,
                out_report_path=self.out_report_path,
                note=self.note,
            )
            self.done.emit(result)
        except Exception as exc:  # noqa: BLE001 - 导入失败必须回到 GUI
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class UserScreenshotImportWorker(QThread):
    """后台导入用户显式提供的离线截图；不连接游戏、不训练模型。"""

    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        image_paths: Sequence[str | Path],
        *,
        label: str,
        provenance: str,
        corpus_dir: str | Path,
        jsonl_path: str | Path,
        dataset_dir: str | Path,
        out_report_path: str | Path,
        checklist_path: str | Path = "assets/real_capture_checklist.example.json",
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self.image_paths = [str(path) for path in image_paths]
        self.label = label
        self.provenance = provenance
        self.corpus_dir = str(corpus_dir)
        self.jsonl_path = str(jsonl_path)
        self.dataset_dir = str(dataset_dir)
        self.out_report_path = str(out_report_path)
        self.checklist_path = str(checklist_path)

    def run(self) -> None:
        try:
            from scripts.import_user_screenshots import import_user_screenshots

            result = import_user_screenshots(
                self.image_paths,
                label=self.label,
                provenance=self.provenance,
                corpus_dir=self.corpus_dir,
                jsonl_path=self.jsonl_path,
                dataset_dir=self.dataset_dir,
                out_report_path=self.out_report_path,
                checklist_path=self.checklist_path,
                fixture=False,
            )
            self.done.emit(result)
        except Exception as exc:  # noqa: BLE001 - 导入失败必须回到 GUI
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class UserScreenshotEvaluationWorker(QThread):
    """后台评测用户真实截图批次；不连接游戏、不训练模型。"""

    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        import_root: str | Path,
        *,
        out_path: str | Path,
        min_known_rate: float = 0.95,
        nn_device: str = "auto",
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self.import_root = str(import_root)
        self.out_path = str(out_path)
        self.min_known_rate = float(min_known_rate)
        self.nn_device = nn_device

    def run(self) -> None:
        try:
            from scripts.evaluate_user_screenshot_imports import evaluate_user_imports

            result = evaluate_user_imports(
                self.import_root,
                out_path=self.out_path,
                min_known_rate=self.min_known_rate,
                nn_device=self.nn_device,
            )
            self.done.emit(result)
        except Exception as exc:  # noqa: BLE001 - 评测失败必须回到 GUI
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class UserScreenshotTrainingWorker(QThread):
    """后台执行用户真实截图前置审计与受控训练。"""

    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        root: str | Path,
        *,
        dataset_build_report: str | Path,
        evaluation_report: str | Path,
        model_dir: str | Path,
        out_report: str | Path,
        epochs: int = 5,
        device: str = "auto",
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self.root = str(root)
        self.dataset_build_report = str(dataset_build_report)
        self.evaluation_report = str(evaluation_report)
        self.model_dir = str(model_dir)
        self.out_report = str(out_report)
        self.epochs = int(epochs)
        self.device = device

    def run(self) -> None:
        try:
            from scripts.train_user_screenshot_model import train_user_screenshot_model

            result = train_user_screenshot_model(
                self.root,
                dataset_build_report=self.dataset_build_report,
                evaluation_report=self.evaluation_report,
                model_dir=self.model_dir,
                out_report=self.out_report,
                epochs=self.epochs,
                device=self.device,
            )
            self.done.emit(result)
        except Exception as exc:  # noqa: BLE001 - 训练失败必须回到 GUI
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class TaskObserverWorker(QThread):
    """有界只读观察任务进度；不创建输入控制器。"""

    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        cfg: Any,
        out_dir: str | Path,
        task_id: str = "daily",
        max_attempts: int = 20,
        interval_seconds: float = 1.0,
        background: bool = True,
        reuse_engine: bool = True,
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.out_dir = str(out_dir)
        self.reuse_engine = bool(reuse_engine)
        self.task_id = task_id
        self.max_attempts = int(max_attempts)
        self.interval_seconds = float(interval_seconds)
        self.background = bool(background)
        self._stop_event = threading.Event()

    def request_stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        try:
            from scripts.observe_real_task import observe_real_task

            report, _ = observe_real_task(
                self.out_dir,
                self.cfg,
                task_id=self.task_id,
                max_attempts=self.max_attempts,
                interval_seconds=self.interval_seconds,
                background=self.background,
                stop_event=self._stop_event,
                reuse_engine=self.reuse_engine,
            )
            self.done.emit(report)
        except Exception as exc:  # noqa: BLE001 - 观察失败必须回到 GUI
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class CoverageAuditWorker(QThread):
    """后台只读审计采集目录，不连接游戏或创建输入控制器。"""

    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, corpus_dir: str | Path, checklist_path: str | Path,
                 report_path: str | Path | None = None, parent: Any = None) -> None:
        super().__init__(parent)
        self.corpus_dir = str(corpus_dir)
        self.checklist_path = str(checklist_path)
        self.report_path = str(report_path) if report_path else ""

    def run(self) -> None:
        try:
            from scripts.audit_real_coverage import audit_manifest_coverage

            reports = [self.report_path] if self.report_path and Path(self.report_path).is_file() else None
            report = audit_manifest_coverage(
                [self.corpus_dir],
                checklist_path=self.checklist_path,
                checklist_reports=reports,
            )
            self.done.emit(report)
        except Exception as exc:  # noqa: BLE001 - 审计失败必须回到 GUI
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class EngineWorker(QThread):
    """按顺序执行选中的任务链。"""

    message = Signal(str)
    failed = Signal(str)
    finished_ok = Signal()

    def __init__(self, ctx: GuiContext, mode: str, scenario: str,
                 task_ids: Sequence[str], max_steps: int, parent: Any = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.mode = mode
        self.scenario = scenario
        self.task_ids = list(task_ids)
        self.max_steps = int(max_steps)
        self._abort_chain = False
        self.progress: Any = None

    def abort_chain(self) -> None:
        """停止整条任务链（engine.request_stop 只中止当前任务）。"""
        self._abort_chain = True

    def _mock_scenario(self, task_id: str) -> str:
        if self.scenario == "stress" or len(self.task_ids) == 1:
            return self.scenario
        return MOCK_TASK_SCENARIOS.get(task_id, self.scenario)

    def _prepare_mock_stack(self, task_id: str) -> dict[str, Any]:
        scenario = self._mock_scenario(task_id)
        previous_stack = self.ctx.stack
        env = self.ctx.ensure_mock_env(scenario)
        if self.ctx.stack is None:
            if previous_stack is not None:
                previous_stack["experience"].close()
            stack = self.ctx.ensure_stack("mock", scenario)
        else:
            env.reset(scenario)
            stack = self.ctx.stack
        self.ctx.scenario = scenario
        return stack

    def run(self) -> None:  # noqa: C901 - 线性流程
        try:
            self.message.emit("正在构建引擎栈…")
            stack = self.ctx.ensure_stack(self.mode, self.scenario)
            engine = stack["engine"]
            from astralpilot.tasks import build_task
            for tid in self.task_ids:
                if self._abort_chain or engine.state.stop_requested:
                    break
                if self.mode == "mock":
                    stack = self._prepare_mock_stack(tid)
                    engine = stack["engine"]
                self.message.emit(f"开始任务：{tid}")
                task = build_task(tid, self.ctx.cfg, stack["store"], stack["navigator"])
                prog = engine.run_task(task, max_steps=self.max_steps)
                self.progress = prog
                self.message.emit(f"任务 {tid} 结束：{prog.status.value}（{prog.message}）")
            self.finished_ok.emit()
        except Exception as e:  # noqa: BLE001 - 任何异常都要回报给 UI，不能让线程静默死掉
            from astralpilot.core.exceptions import GameWindowNotFoundError
            if isinstance(e, GameWindowNotFoundError):
                self.failed.emit(f"未找到游戏窗口：{e}（请确认《崩坏：星穹铁道》正在运行）")
            else:
                self.failed.emit(f"{type(e).__name__}: {e}")


def save_mock_step_history(report: dict[str, Any], out_dir: str | Path) -> dict[str, str]:
    """原子写入一次 mock 连续单步报告，返回路径与 SHA-256。"""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    run_id = str(report["run_id"])
    path = out / f"mock_step_run_{run_id}.json"
    tmp = path.with_name(path.name + ".tmp")
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    try:
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return {
        "path": str(path),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def load_mock_step_history(path: str | Path) -> tuple[dict[str, Any], str]:
    """只读加载并校验 mock 连续单步历史，返回报告与 SHA-256。"""
    source = Path(path)
    data = source.read_bytes()
    report = json.loads(data.decode("utf-8"))
    if not isinstance(report, dict) or report.get("mode") != "mock":
        raise ValueError("不是有效的 mock 连续单步历史")
    if not isinstance(report.get("history"), list):
        raise ValueError("历史文件缺少 history 列表")
    return report, hashlib.sha256(data).hexdigest()


class MockStepWorker(QThread):
    """仅在合成环境执行一次完整感知-动作闭环，不接触真实游戏。"""

    done = Signal(dict)
    step_done = Signal(dict)
    failed = Signal(str)

    def __init__(self, ctx: GuiContext, scenario: str, task_id: str = "daily",
                 mode: str = "mock", out_dir: str | None = None, steps: int = 1,
                 parent: Any = None) -> None:
        super().__init__(parent)
        if not 1 <= int(steps) <= 50:
            raise ValueError("mock 单步步数必须在 1..50 之间")
        self.ctx = ctx
        self.scenario = scenario
        self.task_id = task_id
        self.mode = mode
        self.out_dir = out_dir
        self.steps = int(steps)
        self._stop_event = threading.Event()

    @property
    def stop_requested(self) -> bool:
        return self._stop_event.is_set()

    def request_stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:  # noqa: C901 - 单次闭环线性流程
        try:
            if self.mode != "mock":
                raise RuntimeError("单步执行仅允许 mock 模式")
            import time
            from pathlib import Path

            import cv2

            from astralpilot.action.mock import MockController
            from astralpilot.capture.replay import SyntheticCapture
            from astralpilot.core.config import resolve
            from astralpilot.core.exceptions import SafetyAbortError
            from astralpilot.tasks import build_task
            from astralpilot.tasks.base import TaskContext

            started = time.perf_counter()
            stack = self.ctx.ensure_stack("mock", self.scenario)
            engine = stack["engine"]
            controller = stack["controller"]
            capture = stack["capture"]
            env = self.ctx.env
            if not isinstance(controller, MockController) or not isinstance(capture, SyntheticCapture):
                raise RuntimeError("单步执行拒绝非 mock 控制器或非合成截图源")
            if env is None:
                raise RuntimeError("单步执行缺少合成环境")

            task = build_task(self.task_id, stack["cfg"], stack["store"], stack["navigator"])
            task.begin()
            task_ctx = TaskContext(
                task_id=task.id,
                task=task,
                options=dict(task.options),
                progress={},
                screen_id=engine.state.last_screen,
            )
            task_ctx.snapshot_progress()
            task.on_start(task_ctx)
            subgoals = task.subgoals(task_ctx)
            if not subgoals:
                raise RuntimeError(f"任务 {task.id} 没有可用子目标")
            sub = subgoals[0]
            task_ctx.subgoal = sub
            task_ctx.subgoal_index = 0
            engine.state.current_task = task.id
            engine.state.current_subgoal = sub.name
            engine.state.started_at = 0.0
            engine.state.stop_requested = False
            engine.state.paused = False

            before_image = env.render()
            before = {
                "screen_id": env.screen_id,
                "step_index": int(env.step_index),
                "progress": dict(env.progress),
            }
            out = Path(self.out_dir) if self.out_dir else resolve("data/reports/mock_step")
            out.mkdir(parents=True, exist_ok=True)
            stamp = time.time_ns()

            def save_frame(name: str, image) -> str:
                path = out / f"{name}_{stamp}.png"
                ok, encoded = cv2.imencode(".png", image)
                if not ok:
                    raise RuntimeError(f"单步截图编码失败：{path}")
                path.write_bytes(encoded.tobytes())
                return str(path)

            def build_evidence(perception, estimate) -> dict[str, Any]:
                if perception is None or estimate is None:
                    raise RuntimeError("单步完成但缺少感知证据")

                def rect_data(rect) -> dict[str, int]:
                    return {"x": rect.x, "y": rect.y, "w": rect.w, "h": rect.h}

                templates = sorted(perception.templates, key=lambda hit: -hit.score)[:10]
                texts = sorted(perception.texts, key=lambda hit: -hit.score)[:20]
                nn = perception.nn
                return {
                    "frame_seq": perception.seq,
                    "elapsed_ms": dict(perception.elapsed_ms),
                    "templates": [
                        {"template_id": hit.template_id, "score": round(float(hit.score), 4),
                         "rect": rect_data(hit.rect)}
                        for hit in templates
                    ],
                    "ocr": [
                        {"text": hit.text, "score": round(float(hit.score), 4),
                         "rect": rect_data(hit.rect)}
                        for hit in texts
                    ],
                    "nn": None if nn is None else {
                        "labels": dict(sorted(nn.labels.items(), key=lambda item: -item[1])),
                        "ood_score": float(nn.ood_score),
                        "known": bool(nn.known),
                        "model_version": nn.model_version,
                        "elapsed_ms": round(float(nn.elapsed_ms), 2),
                    },
                    "fusion": {
                        "screen_id": estimate.screen_id,
                        "confidence": round(float(estimate.confidence), 4),
                        "known": bool(estimate.known),
                        "sources": dict(estimate.sources),
                        "labels": dict(estimate.labels),
                        "candidates": [list(item) for item in estimate.candidates],
                        "reason": estimate.reason,
                    },
                }

            before_path = save_frame("before", before_image)
            before_label_count = engine.experience.label_stats()["total"]
            capture.open()
            controller.open()
            old_pseudo_every = engine.ecfg.pseudo_label_every
            old_pseudo_conf = engine.ecfg.pseudo_label_min_conf
            old_dump_unknown = engine.ecfg.save_frame_on_unknown
            engine.ecfg.pseudo_label_every = 10**9
            engine.ecfg.pseudo_label_min_conf = 2.0
            engine.ecfg.save_frame_on_unknown = False
            history: list[dict[str, Any]] = []
            sub_index = 0
            stop_reason = "requested_steps"
            old_stop_hook = getattr(engine, "_stop_hook", None)
            engine.set_stop_hook(lambda: self.stop_requested)
            try:
                for _ in range(self.steps):
                    if self.stop_requested:
                        stop_reason = "user_stopped"
                        break
                    if sub_index >= len(subgoals):
                        stop_reason = "no_subgoals"
                        break
                    sub = subgoals[sub_index]
                    task_ctx.subgoal = sub
                    task_ctx.subgoal_index = sub_index
                    engine.state.current_subgoal = sub.name
                    step_before = {
                        "screen_id": env.screen_id,
                        "step_index": int(env.step_index),
                        "progress": dict(env.progress),
                    }
                    try:
                        record = engine.step(task, task_ctx, sub)
                    except SafetyAbortError:
                        if not self.stop_requested:
                            raise
                        stop_reason = "user_stopped"
                        break
                    evidence = build_evidence(task_ctx.perception, task_ctx.estimate)
                    step_frame_path = save_frame(
                        f"step_{len(history) + 1:02d}", task_ctx.perception.frame.image)
                    step_after = {
                        "screen_id": env.screen_id,
                        "step_index": int(env.step_index),
                        "progress": dict(env.progress),
                    }
                    history_item = {
                        "step": len(history) + 1,
                        "engine_step": record.index,
                        "subgoal": sub.name,
                        "before": step_before,
                        "after": step_after,
                        "record": record.to_dict(),
                        "evidence": evidence,
                        "frame_path": step_frame_path,
                        "frame_sha256": hashlib.sha256(Path(step_frame_path).read_bytes()).hexdigest(),
                    }
                    history.append(history_item)
                    self.step_done.emit(history_item)

                    done = False
                    if sub.predicate is not None:
                        try:
                            done = bool(sub.predicate(task_ctx))
                        except Exception:  # noqa: BLE001
                            done = False
                    elif sub.screen_id:
                        done = task_ctx.screen_id == sub.screen_id
                    if done:
                        task.on_subgoal_done(task_ctx, sub)
                        task_ctx.snapshot_progress()
                        sub_index += 1
                    if task.is_complete(task_ctx):
                        stop_reason = "task_complete"
                        break
                    if sub_index >= len(subgoals):
                        stop_reason = "no_subgoals"
                        break
                if self.stop_requested and stop_reason == "requested_steps":
                    stop_reason = "user_stopped"
            finally:
                engine.ecfg.pseudo_label_every = old_pseudo_every
                engine.ecfg.pseudo_label_min_conf = old_pseudo_conf
                engine.ecfg.save_frame_on_unknown = old_dump_unknown
                engine.set_stop_hook(old_stop_hook)
            if not history and not self.stop_requested:
                raise RuntimeError("mock 连续单步未执行任何步骤")
            after_label_count = engine.experience.label_stats()["total"]

            after_image = env.render()
            after = history[-1]["after"] if history else before
            after_path = save_frame("after", after_image)
            record = history[-1]["record"] if history else {
                "action": "none", "ok": None, "screen_id": before["screen_id"],
                "confidence": 0.0,
            }
            evidence = history[-1]["evidence"] if history else {}
            report = {
                "run_id": str(stamp),
                "mode": "mock",
                "task_id": task.id,
                "subgoal": history[-1]["subgoal"] if history else subgoals[0].name,
                "steps_requested": self.steps,
                "steps_executed": len(history),
                "stop_reason": stop_reason,
                "before": before,
                "after": after,
                "before_frame": before_path,
                "after_frame": after_path,
                "record": record,
                "evidence": evidence,
                "history": history,
                "progress": dict(task_ctx.progress),
                "feedback": dict(controller.last_feedback or {}),
                "mock_input_count": len(history),
                "wall_ms": round((time.perf_counter() - started) * 1000, 2),
                "capture_backend": capture.name,
                "controller_backend": controller.name,
                "real_game_connected": False,
                "real_controller_created": False,
                "keyboard_mouse_input_sent_to_game": False,
                "pseudo_label_created": after_label_count > before_label_count,
                "label_count_before": before_label_count,
                "label_count_after": after_label_count,
            }
            saved = save_mock_step_history(report, out)
            report["history_path"] = saved["path"]
            report["history_sha256"] = saved["sha256"]
            self.done.emit(report)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")


class IterationWorker(QThread):
    """执行一轮自我迭代（导出标注 -> 合并数据集 -> 重训 -> 回归门禁）。"""

    message = Signal(str)
    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, ctx: GuiContext, parent: Any = None) -> None:
        super().__init__(parent)
        self.ctx = ctx

    def run(self) -> None:
        try:
            self.message.emit("模型更新进行中（可能需要数分钟）…")
            rep = self.ctx.improver.run_iteration("gui", force=True)
            self.done.emit(rep.to_dict())
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")


class ModelInfoWorker(QThread):
    """读取 UiNetPredictor.info()（首次会加载模型，耗时数秒）。"""

    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, ctx: GuiContext, parent: Any = None) -> None:
        super().__init__(parent)
        self.ctx = ctx

    def run(self) -> None:
        try:
            engine = self.ctx.engine
            if engine is not None:
                info = engine.perception.nn.info()
            else:
                from astralpilot.perception.uinet.infer import InferConfig, UiNetPredictor
                n = self.ctx.cfg.section("perception.nn")
                pred = UiNetPredictor(InferConfig(
                    model_path=str(n.get("model_path", "assets/models/uinet.pt")),
                    onnx_path=str(n.get("onnx_path", "assets/models/uinet.onnx")),
                    ood_path=str(n.get("ood_path", "assets/models/uinet_ood.npz")),
                    device=str(n.get("device", "auto")), backend=str(n.get("backend", "auto")),
                    input_h=int(n.get("input_height", 256)), input_w=int(n.get("input_width", 448)),
                    threshold=float(n.get("threshold", 0.55)),
                    ood_threshold=(float(n["ood_threshold"]) if n.get("ood_threshold") else None),
                    prefer_onnx=bool(n.get("prefer_onnx", False)),
                ))
                info = pred.info()
            self.done.emit(info)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")


class OfflinePerceptionWorker(QThread):
    """对本地图片运行模板/OCR/UINet/场景融合，不连接游戏或输入设备。"""

    INTERACTION_TASK_KEYWORDS = {
        "daily": ("每日", "实训", "邮件", "签到", "派遣"),
        "main_story": ("主线", "开拓任务", "调查", "对话", "任务目标"),
        "chest": ("宝箱", "开启", "调查"),
        "farming": ("采集", "宝箱", "调查", "战斗"),
    }

    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, cfg: Any, image_path: str, task_id: str = "daily",
                 parent: Any = None, *, shared_state: dict[str, Any] | None = None) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.image_path = image_path
        self.shared_state = shared_state
        if task_id not in (*OFFLINE_TASK_IDS, "all"):
            raise ValueError(f"不支持的离线任务：{task_id}")
        self.task_id = task_id

    @staticmethod
    def _interaction_text(store: Any, perception: Any) -> str:
        parts: list[str] = []
        for hit in getattr(perception, "templates", []) or []:
            template_id = str(
                hit.get("template_id", "") if isinstance(hit, dict)
                else getattr(hit, "template_id", "")
            )
            parts.append(template_id)
            try:
                asset = store.get(template_id)
            except Exception:
                continue
            parts.extend((str(asset.label), str(asset.text)))
        parts.extend(
            str(hit.get("text", "") if isinstance(hit, dict) else getattr(hit, "text", ""))
            for hit in getattr(perception, "texts", []) or []
        )
        return " ".join(parts).lower()

    @classmethod
    def _interaction_guard(cls, store: Any, perception: Any, task_id: str) -> Any:
        from astralpilot.core.types import Action, Decision

        text = cls._interaction_text(store, perception)
        if not text:
            return None
        keywords = cls.INTERACTION_TASK_KEYWORDS.get(task_id, ())
        if any(keyword.lower() in text for keyword in keywords):
            return None
        return Decision(
            action=Action.noop("交互点与当前任务无关"),
            screen_id="interact_prompt",
            confidence=1.0,
            reason="当前交互点没有任务所需语义，不执行交互",
            source="navigation",
            task_id=task_id,
        )

    @staticmethod
    def _task_snapshot(cfg: Any, store: Any, graph: Any, perception: Any,
                       estimate: Any, task_id: str) -> dict[str, Any]:
        from astralpilot.tasks import build_task
        from astralpilot.tasks.base import TaskContext

        task = build_task(task_id, cfg, store, None)
        primary_screen = str(getattr(estimate, "primary", estimate.screen_id))
        ctx = TaskContext(
            task_id=task.id,
            task=task,
            screen_id=primary_screen,
            confidence=float(estimate.confidence),
            known=bool(estimate.known),
            perception=perception,
            estimate=estimate,
            options=dict(task.options),
        )
        ctx.progress.update(task.parse_progress(ctx))
        subgoals: list[dict[str, Any]] = []
        for index, subgoal in enumerate(task.subgoals(ctx)):
            done = bool(subgoal.predicate and subgoal.predicate(ctx))
            if subgoal.screen_id:
                done = done or (ctx.known and ctx.screen_id == subgoal.screen_id)
            subgoals.append({
                "index": index,
                "name": subgoal.name,
                "screen_id": subgoal.screen_id,
                "done": done,
                "optional": subgoal.optional,
                "needs_ocr": subgoal.needs_ocr,
            })
        required = [item for item in subgoals if not item["optional"]]
        return {
            "task_id": task.id,
            "screen_id": primary_screen,
            "known": bool(estimate.known),
            "progress": dict(ctx.progress),
            "complete": bool(task.is_complete(ctx)),
            "subgoals": subgoals,
            "required_completed": sum(bool(item["done"]) for item in required),
            "required_total": len(required),
        }

    @staticmethod
    def _decision_preview(cfg: Any, store: Any, graph: Any, perception: Any,
                          estimate: Any, task_id: str) -> dict[str, Any]:
        from astralpilot.core.types import Action, Decision
        from astralpilot.tasks import build_task
        from astralpilot.tasks.base import TaskContext

        task = build_task(task_id, cfg, store, None)
        primary_screen = str(getattr(estimate, "primary", estimate.screen_id))
        ctx = TaskContext(
            task_id=task.id,
            task=task,
            screen_id=primary_screen,
            confidence=float(estimate.confidence),
            known=bool(estimate.known),
            perception=perception,
            estimate=estimate,
            options=dict(task.options),
        )
        ctx.progress.update(task.parse_progress(ctx))
        selected = None
        for index, subgoal in enumerate(task.subgoals(ctx)):
            done = bool(subgoal.predicate and subgoal.predicate(ctx))
            if subgoal.screen_id:
                done = done or (ctx.known and ctx.screen_id == subgoal.screen_id)
            if not done:
                selected = subgoal
                ctx.subgoal = subgoal
                ctx.subgoal_index = index
                break

        interaction_guard = (
            OfflinePerceptionWorker._interaction_guard(store, perception, task.id)
            if primary_screen == "interact_prompt" else None
        )

        if task.is_complete(ctx):
            decision = Decision(
                action=Action.noop("任务已完成"),
                screen_id=ctx.screen_id,
                confidence=ctx.confidence,
                reason="任务已完成，无需下一步",
                source="task",
                task_id=task.id,
            )
        elif interaction_guard is not None:
            decision = interaction_guard
        elif ctx.screen_id == "map":
            decision = Decision(
                action=Action.press("esc", "关闭地图"),
                screen_id=ctx.screen_id,
                confidence=ctx.confidence,
                reason="地图界面遮挡大世界，关闭后继续任务",
                source="navigation",
                task_id=task.id,
            )
        elif selected is None:
            decision = Decision(
                action=Action.noop("没有可执行子目标"),
                screen_id=ctx.screen_id,
                confidence=ctx.confidence,
                reason="没有找到未完成子目标",
                source="task",
                task_id=task.id,
            )
        else:
            decision = task.handle_screen(ctx)
            if decision is None:
                decision = Decision(
                    action=Action.noop("任务处理器未返回动作"),
                    screen_id=ctx.screen_id,
                    confidence=ctx.confidence,
                    reason="当前界面需要通用规划器",
                    source="task",
                    task_id=task.id,
                )

        return {
            "task_id": task.id,
            "subgoal": selected.name if selected is not None else "—",
            "action": decision.action.to_dict(),
            "describe": decision.action.describe(),
            "reason": decision.reason,
            "source": decision.source,
            "dry_run": True,
            "input_sent": False,
        }

    def run(self) -> None:
        try:
            import time

            import cv2
            import numpy as np

            from astralpilot.cognition.state import FusionConfig, StateEstimator
            from astralpilot.core.config import resolve
            from astralpilot.core.types import Frame, LOGICAL_H, LOGICAL_W
            from astralpilot.perception.assets import AssetStore
            from astralpilot.perception.fusion import PerceptionEngine
            from astralpilot.runtime.bootstrap import build_perception, build_screen_graph

            path = resolve(self.image_path)
            if not path.is_file():
                raise FileNotFoundError(f"图片不存在: {path}")
            image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
            if image is None:
                raise ValueError(f"图片无法解码: {path}")
            height, width = image.shape[:2]
            aspect_ratio_error = abs(width / height - 16 / 9) / (16 / 9)
            if aspect_ratio_error > 1e-3:
                raise ValueError(
                    f"图片必须为 16:9（相对误差不超过0.1%），实际为 {width}x{height}，"
                    f"相对误差 {aspect_ratio_error:.4%}: {path}"
                )
            frame = Frame(image=image, seq=1, source=str(path))
            if self.shared_state is not None and self.shared_state:
                store = self.shared_state["store"]
                graph = self.shared_state["graph"]
                perception = PerceptionEngine(
                    store, graph,
                    self.shared_state["matcher"],
                    self.shared_state["ocr"],
                    self.shared_state["nn"],
                    self.shared_state["config"],
                )
            else:
                store = AssetStore(root=resolve("assets/templates"), namespaces=("mock", "real"))
                store.load_index(force=True)
                graph = build_screen_graph(self.cfg)
                perception = build_perception(self.cfg, store, graph)
                if self.shared_state is not None:
                    self.shared_state.update({
                        "store": store,
                        "graph": graph,
                        "matcher": perception.matcher,
                        "ocr": perception.ocr,
                        "nn": perception.nn,
                        "config": perception.cfg,
                    })
            if self.shared_state is not None:
                perception.ocr._cache.clear()
                perception.ocr._last_run = 0.0
            started = time.perf_counter()
            perc = perception.perceive(frame, need_ocr=True)
            fusion = self.cfg.section("perception.fusion")
            estimator = StateEstimator(graph, FusionConfig(
                weights=dict(fusion.get("weights", {"template": 1.0, "ocr": 0.85, "nn": 1.15})),
                nn_bonus_when_agree=float(fusion.get("nn_bonus_when_agree", 0.12)),
                unknown_threshold=float(fusion.get("unknown_threshold", 0.45)),
                min_known_confidence=float(fusion.get("min_known_confidence",
                                                    fusion.get("unknown_threshold", 0.45))),
            ))
            estimate = estimator.estimate(perc)
            wall_ms = (time.perf_counter() - started) * 1000
            prediction = perc.nn
            assets = store.stats()
            if self.task_id == "all":
                decision = None
                decisions = {
                    task_id: self._decision_preview(
                        self.cfg, store, graph, perc, estimate, task_id,
                    )
                    for task_id in OFFLINE_TASK_IDS
                }
                task_snapshot = None
                task_snapshots = {
                    task_id: self._task_snapshot(
                        self.cfg, store, graph, perc, estimate, task_id,
                    )
                    for task_id in OFFLINE_TASK_IDS
                }
            else:
                decision = self._decision_preview(
                    self.cfg, store, graph, perc, estimate, self.task_id,
                )
                decisions = None
                task_snapshot = self._task_snapshot(
                    self.cfg, store, graph, perc, estimate, self.task_id,
                )
                task_snapshots = None
            state_candidates = estimator.top_candidates(8)
            vetoed = [
                estimator.explain(item.screen_id)
                for item in estimator.last_breakdown if item.veto
            ]
            self.done.emit({
                "image_path": str(path),
                "width": width,
                "height": height,
                "coordinate_contract": {
                    "recognition_space": "logical",
                    "logical_size": [LOGICAL_W, LOGICAL_H],
                    "capture_size": [width, height],
                    "rect_fields": ["templates", "ocr"],
                    "real_input_conversion": "Frame.to_real",
                },
                "primary": estimate.primary,
                "screen_id": estimate.screen_id,
                "confidence": round(float(estimate.confidence), 5),
                "known": bool(estimate.known),
                "reason": estimate.reason,
                "sources": estimate.sources,
                "candidates": [list(item) for item in estimate.candidates[:8]],
                "state_candidates": state_candidates,
                "vetoed": vetoed,
                "templates": [
                    {"template_id": hit.template_id, "score": round(float(hit.score), 5),
                     "rect": list(hit.rect.as_tuple())}
                    for hit in sorted(perc.templates, key=lambda item: -item.score)[:20]
                ],
                "ocr": [
                    {"text": hit.text, "score": round(float(hit.score), 5),
                     "rect": list(hit.rect.as_tuple())}
                    for hit in sorted(perc.texts, key=lambda item: -item.score)[:50]
                ],
                "nn": None if prediction is None else {
                    "labels": prediction.labels,
                    "known": bool(prediction.known),
                    "ood_score": round(float(prediction.ood_score), 5),
                    "model_version": prediction.model_version,
                },
                "model": perception.nn.info(),
                "assets": {"templates": assets["templates"], "missing_files": assets["missing_files"]},
                "elapsed_ms": {key: round(float(value), 2) for key, value in perc.elapsed_ms.items()},
                "wall_ms": round(wall_ms, 2),
                "input_controller_created": False,
                "game_window_connected": False,
                "decision": decision,
                "decisions": decisions,
                "task_snapshot": task_snapshot,
                "task_snapshots": task_snapshots,
            })
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")


class RealMapTemplateWorker(QThread):
    """后台验证真实地图模板正负例，不连接游戏、不发送输入。"""

    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        positive_images: list[str],
        negative_images: list[str],
        out_dir: str | Path,
        parent: Any = None,
        *,
        min_score: float = 0.90,
        scales: list[float] | None = None,
        template_id: str = "real/map/title_real",
    ) -> None:
        super().__init__(parent)
        self.positive_images = list(positive_images)
        self.negative_images = list(negative_images)
        self.out_dir = str(out_dir)
        self.min_score = float(min_score)
        self.scales = list(scales or [0.75, 1.0, 1.25])
        self.template_id = template_id

    def run(self) -> None:
        try:
            from scripts.verify_real_map_template import run_verification

            report, exit_code = run_verification(
                positive_images=self.positive_images,
                negative_images=self.negative_images,
                out_dir=self.out_dir,
                template_id=self.template_id,
                min_score=self.min_score,
                scales=self.scales,
            )
            report["verification_exit_code"] = exit_code
            self.done.emit(report)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")


class RealModePreflightWorker(QThread):
    """后台只读检查真实游戏窗口与截图比例，不创建输入控制器。"""

    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        cfg: Any,
        parent: Any = None,
        out_dir: str | Path | None = None,
        *,
        wait_seconds: float = 0.0,
        interval_seconds: float = 0.5,
        capture_attempt_limit: int = 1,
    ) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.out_dir = str(out_dir) if out_dir else ""
        self.wait_seconds = float(wait_seconds)
        self.interval_seconds = float(interval_seconds)
        self.capture_attempt_limit = int(capture_attempt_limit)

    def run(self) -> None:
        try:
            from astralpilot.core.config import resolve
            from scripts.verify_real_preflight import run_preflight

            directory = self.out_dir or resolve("data/reports/real_mode_preflight")
            report, exit_code = run_preflight(
                directory,
                self.cfg,
                wait_seconds=self.wait_seconds,
                interval_seconds=self.interval_seconds,
                capture_attempt_limit=self.capture_attempt_limit,
            )
            if exit_code == 0:
                self.done.emit(report)
            else:
                self.failed.emit(f"{report.get('error_type', 'Error')}: {report.get('error', '')}")
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")


class AuditedCandidateLoadWorker(QThread):
    """只读加载并校验审计候选队列，不连接游戏。"""

    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, manifest_path: str | Path, parent: Any = None) -> None:
        super().__init__(parent)
        self.manifest_path = str(manifest_path)

    def run(self) -> None:
        try:
            from astralpilot.gui.candidate_review import load_candidate_queue

            self.done.emit(load_candidate_queue(self.manifest_path))
        except Exception as exc:  # noqa: BLE001 - 加载失败必须回到 GUI
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class AuditedCandidateReviewWorker(QThread):
    """把单条显式人工复核决定写入队列外 JSONL。"""

    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        manifest_path: str | Path,
        *,
        sha256: str,
        decision: str,
        label: str,
        reviewer: str,
        note: str = "",
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self.manifest_path = str(manifest_path)
        self.sha256 = sha256
        self.decision = decision
        self.label = label
        self.reviewer = reviewer
        self.note = note

    def run(self) -> None:
        try:
            from scripts.review_audited_candidate import review_audited_candidate

            result = review_audited_candidate(
                self.manifest_path,
                sha256=self.sha256,
                decision=self.decision,
                label=self.label,
                reviewer=self.reviewer,
                note=self.note,
            )
            self.done.emit(result)
        except Exception as exc:  # noqa: BLE001 - 复核失败必须回到 GUI
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class AuditedCandidateImportWorker(QThread):
    """导入一条已显式接受的人工复核候选，不训练模型。"""

    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        decisions_path: str | Path,
        *,
        sha256: str,
        corpus_dir: str | Path,
        jsonl_path: str | Path,
        dataset_dir: str | Path,
        out_report_path: str | Path,
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self.decisions_path = str(decisions_path)
        self.sha256 = sha256
        self.corpus_dir = str(corpus_dir)
        self.jsonl_path = str(jsonl_path)
        self.dataset_dir = str(dataset_dir)
        self.out_report_path = str(out_report_path)

    def run(self) -> None:
        try:
            from scripts.import_reviewed_audited_candidate import import_reviewed_audited_candidate

            result = import_reviewed_audited_candidate(
                self.decisions_path,
                sha256=self.sha256,
                corpus_dir=self.corpus_dir,
                jsonl_path=self.jsonl_path,
                dataset_dir=self.dataset_dir,
                out_report_path=self.out_report_path,
            )
            result.setdefault("dataset_imported", result.get("already_imported") is True)
            result.setdefault("corpus_created", False)
            result.setdefault("model_trained", False)
            result.setdefault("game_window_connected", False)
            result.setdefault("input_controller_created", False)
            result.setdefault("keyboard_mouse_input_sent", False)
            result.setdefault("coverage_counted", False)
            self.done.emit(result)
        except Exception as exc:  # noqa: BLE001 - 导入失败必须回到 GUI
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class AuditedImportEvaluationWorker(QThread):
    """后台评测已复核候选导入；不连接游戏、不训练模型。"""

    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        import_root: str | Path,
        *,
        out_path: str | Path,
        nn_device: str = "auto",
        min_known_rate: float | None = None,
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        if min_known_rate is not None and (
            not math.isfinite(min_known_rate) or not 0 <= min_known_rate <= 1
        ):
            raise ValueError("min_known_rate 必须是 0 到 1 之间的有限数")
        self.import_root = str(import_root)
        self.out_path = str(out_path)
        self.nn_device = nn_device
        self.min_known_rate = min_known_rate

    def run(self) -> None:
        try:
            from scripts.evaluate_reviewed_candidate_imports import evaluate_reviewed_imports

            result = evaluate_reviewed_imports(
                self.import_root,
                out_path=self.out_path,
                allow_fixtures=False,
                nn_device=self.nn_device,
                min_known_rate=self.min_known_rate,
            )
            self.done.emit(result)
        except Exception as exc:  # noqa: BLE001 - 评测失败必须回到 GUI
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class GameCaptureWorker(QThread):
    """后台只读捕获一帧真实游戏截图，不创建输入控制器。"""

    done = Signal(str)
    failed = Signal(str)

    def __init__(self, cfg: Any, parent: Any = None) -> None:
        super().__init__(parent)
        self.cfg = cfg

    def run(self) -> None:
        capture = None
        try:
            import json
            import time

            import cv2

            from astralpilot.capture.window import WindowCapture
            from astralpilot.core.config import resolve

            capture = WindowCapture(
                title_keywords=self.cfg.get("game.window_title_keywords"),
                class_name=self.cfg.get("game.window_class", "UnityWndClass"),
                background=True,
                backend="printwindow",
            )
            capture.open()
            if not capture.hwnd:
                raise RuntimeError("未取得游戏窗口句柄")
            image = capture.grab()
            height, width = image.shape[:2]
            aspect_ratio_error = abs(width / height - 16 / 9) / (16 / 9)
            if aspect_ratio_error > 1e-3:
                raise ValueError(
                    f"截图必须为 16:9（相对误差不超过0.1%），实际为 {width}x{height}，"
                    f"相对误差 {aspect_ratio_error:.4%}"
                )
            directory = resolve("data/reports/gui_captures")
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / f"capture_{time.time_ns()}.png"
            ok, encoded = cv2.imencode(".png", image)
            if not ok:
                raise RuntimeError(f"PNG 编码失败: {path}")
            path.write_bytes(encoded.tobytes())
            report = {
                "path": str(path),
                "width": width,
                "height": height,
                "hwnd": int(capture.hwnd),
                "background": True,
                "input_controller_created": False,
                "keyboard_mouse_input_sent": False,
            }
            (directory / f"{path.stem}.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8",
            )
            self.done.emit(str(path))
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")
        finally:
            if capture is not None:
                capture.close()
