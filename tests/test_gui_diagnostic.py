from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6", reason="GUI extra is not installed")
pytest.importorskip("qfluentwidgets", reason="GUI extra is not installed")

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from astralpilot.core.config import Config
from astralpilot.core.types import Action, Decision
from astralpilot.gui.app import _register_cjk_fonts
from astralpilot.gui.pages import diagnostic as diagnostic_module
from astralpilot.gui.workers import OFFLINE_TASK_IDS, OfflinePerceptionWorker
from astralpilot.tasks.base import SubGoal


class FakeOfflineWorker(QObject):
    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, cfg, image_path, task_id="daily", parent=None) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.image_path = image_path
        self.task_id = task_id
        self.running = False

    def start(self) -> None:
        self.running = True

    def isRunning(self) -> bool:
        return self.running


class FakeGameCaptureWorker(QObject):
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, cfg, parent=None) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.running = False

    def start(self) -> None:
        self.running = True

    def isRunning(self) -> bool:
        return self.running


class FakeRealMapTemplateWorker(QObject):
    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        positive_images,
        negative_images,
        out_dir,
        parent=None,
        *,
        min_score=0.90,
        scales=None,
        template_id="real/map/title_real",
    ) -> None:
        super().__init__(parent)
        self.positive_images = list(positive_images)
        self.negative_images = list(negative_images)
        self.out_dir = str(out_dir)
        self.min_score = float(min_score)
        self.scales = list(scales or [0.75, 1.0, 1.25])
        self.template_id = template_id
        self.running = False

    def start(self) -> None:
        self.running = True

    def isRunning(self) -> bool:
        return self.running


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _register_cjk_fonts()
    app.setFont(QFont("Microsoft YaHei", 10))
    yield app
    app.quit()
    app.processEvents()


@pytest.fixture
def diagnostic_page(qapp, monkeypatch):
    monkeypatch.setattr(diagnostic_module, "OfflinePerceptionWorker", FakeOfflineWorker)
    monkeypatch.setattr(diagnostic_module, "GameCaptureWorker", FakeGameCaptureWorker)
    monkeypatch.setattr(diagnostic_module, "RealMapTemplateWorker", FakeRealMapTemplateWorker)
    ctx = SimpleNamespace(cfg=Config())
    page = diagnostic_module.DiagnosticPage(ctx)
    page.resize(1100, 900)
    page.show()
    qapp.processEvents()
    yield page, qapp
    if page.worker is not None:
        page.worker.running = False
    if page.capture_worker is not None:
        page.capture_worker.running = False
    if page.map_worker is not None:
        page.map_worker.running = False
    page.close()
    page.deleteLater()
    qapp.processEvents()


def _process(app: QApplication) -> None:
    for _ in range(4):
        app.processEvents()


def _result() -> dict:
    return {
        "primary": "mail",
        "confidence": 0.93,
        "known": True,
        "wall_ms": 12.34,
        "reason": "template and OCR agree",
        "nn": {"labels": ["mail"], "known": True, "ood_score": 0.1, "model_version": "test"},
        "candidates": [["mail", 0.93], ["main_menu", 0.2]],
        "sources": {"template": 1.0, "ocr": 0.9},
        "state_candidates": [{
            "screen_id": "mail", "total": 0.93, "template": 1.0,
            "ocr": 0.9, "ocr_semantic": False, "nn": 0.8,
            "veto": False, "evidence": ["tpl:mail=1.0"],
        }],
        "vetoed": [{
            "screen_id": "main_menu", "veto": True,
            "evidence": ["veto:OCR排斥组['背包', '光锥']"],
        }],
        "decision": {
            "task_id": "daily",
            "subgoal": "领取邮件",
            "action": {"kind": "click", "x": 1600, "y": 918},
            "describe": "click(1600,918)",
            "reason": "邮件一键领取",
            "source": "task",
            "dry_run": True,
            "input_sent": False,
        },
        "templates": [{"template_id": "mock/mail/btn_claim_all", "score": 1.0,
                       "rect": [1460, 880, 280, 76]}],
        "ocr": [{"text": "一键领取", "score": 0.99, "rect": [1541, 897, 120, 42]}],
    }


def test_decision_preview_uses_task_handler_without_input(monkeypatch) -> None:
    seen = {}

    class FakeTask:
        id = "daily"
        options = {"mail": True}

        def parse_progress(self, ctx):
            return {"unread_mails": 2}

        def subgoals(self, ctx):
            return [SubGoal(name="领取邮件", predicate=lambda _: False)]

        def is_complete(self, ctx):
            return False

        def handle_screen(self, ctx):
            seen["screen_id"] = ctx.screen_id
            seen["subgoal"] = ctx.subgoal.name
            seen["progress"] = dict(ctx.progress)
            return Decision(
                action=Action.click(1600, 918, reason="邮件一键领取"),
                screen_id=ctx.screen_id,
                confidence=ctx.confidence,
                reason="邮件一键领取",
                source="task",
                task_id=ctx.task_id,
            )

    monkeypatch.setattr("astralpilot.tasks.build_task", lambda *args: FakeTask())
    estimate = SimpleNamespace(screen_id="mail", confidence=0.9, known=True)

    result = OfflinePerceptionWorker._decision_preview(
        Config(), object(), object(), object(), estimate, "daily",
    )

    assert seen == {"screen_id": "mail", "subgoal": "领取邮件", "progress": {"unread_mails": 2}}
    assert result["describe"] == "click(1600,918)"
    assert result["dry_run"] is True
    assert result["input_sent"] is False


@pytest.mark.parametrize("task_id", OFFLINE_TASK_IDS)
def test_decision_preview_map_closes_for_every_task(monkeypatch, task_id) -> None:
    class FakeTask:
        options = {}

        def __init__(self, selected_id):
            self.id = selected_id

        def parse_progress(self, ctx):
            return {}

        def subgoals(self, ctx):
            return [SubGoal(name="返回大世界", screen_id="world")]

        def is_complete(self, ctx):
            return False

        def handle_screen(self, ctx):
            return None

    monkeypatch.setattr("astralpilot.tasks.build_task", lambda task_id, *args: FakeTask(task_id))
    estimate = SimpleNamespace(screen_id="map", confidence=1.0, known=True)

    result = OfflinePerceptionWorker._decision_preview(
        Config(), object(), object(), object(), estimate, task_id,
    )

    assert result["action"]["kind"] == "key"
    assert result["action"]["key"] == "esc"
    assert result["describe"] == "key(esc)"
    assert result["source"] == "navigation"
    assert result["reason"]
    assert result["dry_run"] is True
    assert result["input_sent"] is False


def test_decision_preview_uses_overlay_primary_screen(monkeypatch) -> None:
    seen = {}

    class FakeTask:
        options = {}

        def __init__(self):
            self.id = "main_story"

        def parse_progress(self, ctx):
            return {}

        def subgoals(self, ctx):
            return [SubGoal(name="推进剧情", screen_id="world")]

        def is_complete(self, ctx):
            return False

        def handle_screen(self, ctx):
            seen["screen_id"] = ctx.screen_id
            return Decision(
                action=Action.press("f", "交互"),
                screen_id=ctx.screen_id,
                confidence=ctx.confidence,
                reason="交互提示",
                source="task",
                task_id=self.id,
            )

    monkeypatch.setattr("astralpilot.tasks.build_task", lambda *args: FakeTask())
    estimate = SimpleNamespace(screen_id="world", primary="interact_prompt", confidence=1.0, known=True)

    result = OfflinePerceptionWorker._decision_preview(
        Config(), object(), object(), object(), estimate, "main_story",
    )

    assert seen["screen_id"] == "interact_prompt"
    assert result["action"]["key"] == "f"
    assert result["dry_run"] is True
    assert result["input_sent"] is False


@pytest.mark.parametrize("task_id", OFFLINE_TASK_IDS)
def test_unrelated_interaction_prompt_blocks_task_action(monkeypatch, task_id) -> None:
    called = []

    class FakeStore:
        def get(self, template_id):
            return SimpleNamespace(label="货币战争", text="货币战争")

    class FakeTask:
        options = {}

        def __init__(self):
            self.id = task_id

        def parse_progress(self, ctx):
            return {}

        def subgoals(self, ctx):
            return [SubGoal(name="继续任务", screen_id="world")]

        def is_complete(self, ctx):
            return False

        def handle_screen(self, ctx):
            called.append(ctx.screen_id)
            return Decision(
                action=Action.press("f", "交互"),
                screen_id=ctx.screen_id,
                confidence=ctx.confidence,
                reason="交互",
                source="task",
                task_id=self.id,
            )

    monkeypatch.setattr("astralpilot.tasks.build_task", lambda *args: FakeTask())
    perception = SimpleNamespace(
        templates=[{"template_id": "real/interact_prompt/btn_currency_wars"}],
        texts=[],
    )
    estimate = SimpleNamespace(screen_id="world", primary="interact_prompt", confidence=1.0, known=True)

    result = OfflinePerceptionWorker._decision_preview(
        Config(), FakeStore(), object(), perception, estimate, task_id,
    )

    assert result["action"]["kind"] == "noop"
    assert result["source"] == "navigation"
    assert result["dry_run"] is True
    assert result["input_sent"] is False
    assert called == []


def test_relevant_interaction_prompt_reaches_task_handler(monkeypatch) -> None:
    called = []

    class FakeStore:
        def get(self, template_id):
            return SimpleNamespace(label="开启宝箱", text="开启宝箱")

    class FakeTask:
        options = {}

        def __init__(self):
            self.id = "chest"

        def parse_progress(self, ctx):
            return {}

        def subgoals(self, ctx):
            return [SubGoal(name="探测宝箱", screen_id="world")]

        def is_complete(self, ctx):
            return False

        def handle_screen(self, ctx):
            called.append(ctx.screen_id)
            return Decision(
                action=Action.press("f", "开启宝箱"),
                screen_id=ctx.screen_id,
                confidence=ctx.confidence,
                reason="开启宝箱",
                source="task",
                task_id=self.id,
            )

    monkeypatch.setattr("astralpilot.tasks.build_task", lambda *args: FakeTask())
    perception = SimpleNamespace(
        templates=[{"template_id": "real/interact_prompt/btn_chest"}],
        texts=[],
    )
    estimate = SimpleNamespace(screen_id="world", primary="interact_prompt", confidence=1.0, known=True)

    result = OfflinePerceptionWorker._decision_preview(
        Config(), FakeStore(), object(), perception, estimate, "chest",
    )

    assert called == ["interact_prompt"]
    assert result["action"]["key"] == "f"
    assert result["source"] == "task"
    assert result["dry_run"] is True
    assert result["input_sent"] is False


def test_diagnostic_requires_image_before_start(diagnostic_page) -> None:
    page, app = diagnostic_page

    QTest.mouseClick(page.btn_analyze, Qt.LeftButton)
    _process(app)

    assert page.status_label.text() == "请先选择图片"
    assert page.worker is None
    assert page.btn_analyze.isEnabled()


def test_analyze_image_starts_offline_worker_with_selected_task(diagnostic_page) -> None:
    page, app = diagnostic_page
    image = Path(
        "D:/xiix/data/reports/iteration24_real_perception_offline/1795490526241396900/before.png"
    )

    assert page.analyze_image(image, "main_story") is True
    _process(app)

    assert page.task_combo.currentText() == "主线推进"
    assert page.task_combo.currentData() == "main_story"
    assert page.image_path == image
    assert isinstance(page.worker, FakeOfflineWorker)
    assert page.worker.task_id == "main_story"
    assert page.worker.image_path == str(image)
    assert page.worker.isRunning()
    assert page.status_label.text() == "识别中…"


def test_preflight_analysis_emits_result_signal(diagnostic_page) -> None:
    page, app = diagnostic_page
    image = Path(
        "D:/xiix/data/reports/iteration24_real_perception_offline/1795490526241396900/before.png"
    )
    events = []
    page.preflight_analysis_done.connect(events.append)
    assert page.analyze_image(image, "daily", notify_preflight=True) is True
    worker = page.worker
    worker.running = False
    result = _result()
    worker.done.emit(result)
    _process(app)

    assert events == [result]
    assert page._notify_preflight is False


def test_analyze_image_does_not_replace_running_worker_input(diagnostic_page) -> None:
    page, app = diagnostic_page
    image = Path(
        "D:/xiix/data/reports/iteration24_real_perception_offline/1795490526241396900/before.png"
    )
    assert page.analyze_image(image, "main_story") is True
    worker = page.worker

    assert page.analyze_image("D:/xiix/another.png", "daily") is False
    _process(app)

    assert page.worker is worker
    assert page.image_path == image
    assert page.task_combo.currentText() == "主线推进"
    assert page.task_combo.currentData() == "main_story"
    assert page.status_label.text() == "识别进行中，请等待完成"


def test_analyze_image_rejects_missing_file(diagnostic_page) -> None:
    page, _ = diagnostic_page

    assert page.analyze_image(Path("D:/xiix/missing.png"), "daily") is False
    assert page.worker is None
    assert page.status_label.text() == "图片读取失败"


def test_diagnostic_success_renders_perception_and_recovers(
    diagnostic_page, tmp_path, monkeypatch,
) -> None:
    page, app = diagnostic_page
    page.image_path = Path(
        "D:/xiix/data/reports/iteration24_real_perception_offline/1795490526241396900/before.png"
    )

    QTest.mouseClick(page.btn_analyze, Qt.LeftButton)
    _process(app)
    worker = page.worker
    assert isinstance(worker, FakeOfflineWorker)
    assert worker.isRunning()
    assert worker.image_path == str(page.image_path)
    assert worker.task_id == "daily"
    assert not page.btn_analyze.isEnabled()
    assert page.status_label.text() == "识别中…"

    QTest.mouseClick(page.btn_analyze, Qt.LeftButton)
    _process(app)
    assert page.worker is worker

    worker.running = False
    worker.done.emit(_result())
    _process(app)

    assert page.btn_analyze.isEnabled()
    assert page.status_label.text() == "识别完成"
    assert page.summary["primary"].text() == "mail"
    assert page.summary["confidence"].text() == "0.930"
    assert page.summary["known"].text() == "是"
    assert page.summary["wall_ms"].text() == "12.34"
    assert page.templates.rowCount() == 1
    assert page.templates.item(0, 0).text() == "mock/mail/btn_claim_all"
    assert page.ocr.rowCount() == 1
    assert page.ocr.item(0, 0).text() == "一键领取"
    assert "mail" in page.nn_label.text()
    assert "main_menu" in page.veto_label.text()
    assert "OCR排斥组" in page.veto_label.text()
    assert "操作预览：每日任务｜领取邮件" in page.decision_label.text()
    assert "操作：click(1600,918)" in page.decision_label.text()
    assert "未发送键鼠输入" in page.decision_label.text()
    assert page.annotated_pixmap is not None
    assert page.btn_save_annotated.isEnabled()
    assert page.btn_save_report.isEnabled()

    annotated = tmp_path / "annotated.png"
    monkeypatch.setattr(
        diagnostic_module.QFileDialog, "getSaveFileName",
        lambda *args: (str(annotated), ""),
    )
    QTest.mouseClick(page.btn_save_annotated, Qt.LeftButton)
    _process(app)
    assert annotated.is_file()
    assert page.status_label.text() == f"识别图已保存：{annotated}"

    report_path = tmp_path / "diagnostic.json"
    monkeypatch.setattr(
        diagnostic_module.QFileDialog, "getSaveFileName",
        lambda *args: (str(report_path), ""),
    )
    QTest.mouseClick(page.btn_save_report, Qt.LeftButton)
    _process(app)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["schema_version"] == 1
    assert report["mode"] == "offline_dry_run"
    assert report["image"]["path"] == str(page.image_path)
    assert report["image"]["sha256"] == hashlib.sha256(page.image_path.read_bytes()).hexdigest()
    assert report["result"] == page.last_result
    assert report["result"]["decision"]["dry_run"] is True
    assert report["result"]["decision"]["input_sent"] is False
    assert page.status_label.text() == f"识别报告已保存：{report_path}"

    artifact = os.environ.get("ASTRALPILOT_DIAGNOSTIC_GUI_ARTIFACT")
    if artifact:
        output = Path(artifact)
        output.parent.mkdir(parents=True, exist_ok=True)
        assert page.grab().save(str(output))


def test_diagnostic_derives_veto_details_from_state_candidates(diagnostic_page) -> None:
    page, _ = diagnostic_page
    page.image_path = Path(
        "D:/xiix/data/reports/iteration24_real_perception_offline/1795490526241396900/before.png"
    )
    result = _result()
    result.pop("vetoed")
    result["state_candidates"].append({
        "screen_id": "main_menu",
        "veto": True,
        "evidence": ["veto:OCR排斥组['背包', '光锥']"],
    })

    page._on_done(result)

    assert "main_menu" in page.veto_label.text()
    assert "OCR排斥组" in page.veto_label.text()


def test_diagnostic_report_requires_result(diagnostic_page) -> None:
    page, _ = diagnostic_page

    assert not page.btn_save_report.isEnabled()
    page._save_report()

    assert page.status_label.text() == "没有可保存的识别报告"


def test_diagnostic_report_write_failure_is_visible(diagnostic_page, monkeypatch) -> None:
    page, app = diagnostic_page
    page.image_path = Path(
        "D:/xiix/data/reports/iteration24_real_perception_offline/1795490526241396900/before.png"
    )
    page._on_done(_result())
    monkeypatch.setattr(
        diagnostic_module.QFileDialog, "getSaveFileName",
        lambda *args: (str(page.image_path.parent / "report.json"), ""),
    )

    def fail_write(*args, **kwargs):
        raise PermissionError("report is read-only")

    monkeypatch.setattr(diagnostic_module.Path, "write_text", fail_write)
    QTest.mouseClick(page.btn_save_report, Qt.LeftButton)
    _process(app)

    assert page.status_label.text() == (
        "识别报告保存失败：PermissionError: report is read-only"
    )
    assert page.btn_save_report.isEnabled()


def test_diagnostic_failure_is_visible_and_recovers(diagnostic_page) -> None:
    page, app = diagnostic_page
    page.image_path = Path("D:/xiix/missing.png")

    QTest.mouseClick(page.btn_analyze, Qt.LeftButton)
    _process(app)
    worker = page.worker
    worker.running = False
    worker.failed.emit("FileNotFoundError: 图片不存在")
    _process(app)

    assert page.btn_analyze.isEnabled()
    assert page.status_label.text() == "识别失败：FileNotFoundError: 图片不存在"


def test_game_capture_failure_is_visible_and_recovers(diagnostic_page) -> None:
    page, app = diagnostic_page

    QTest.mouseClick(page.btn_capture_game, Qt.LeftButton)
    _process(app)
    worker = page.capture_worker
    assert isinstance(worker, FakeGameCaptureWorker)
    assert worker.isRunning()
    assert not page.btn_capture_game.isEnabled()
    assert page.status_label.text() == "正在截取游戏画面…"

    worker.running = False
    worker.failed.emit("GameWindowNotFoundError: 未找到游戏窗口")
    _process(app)

    assert page.btn_capture_game.isEnabled()
    assert page.status_label.text() == "游戏画面获取失败：GameWindowNotFoundError: 未找到游戏窗口"
    assert page.worker is None

    artifact = os.environ.get("ASTRALPILOT_GAME_CAPTURE_GUI_ARTIFACT")
    if artifact:
        output = Path(artifact)
        output.parent.mkdir(parents=True, exist_ok=True)
        assert page.grab().save(str(output))


def test_game_capture_success_starts_offline_diagnostic(diagnostic_page) -> None:
    page, app = diagnostic_page
    image = Path(
        "D:/xiix/data/reports/iteration24_real_perception_offline/1795490526241396900/before.png"
    )

    QTest.mouseClick(page.btn_capture_game, Qt.LeftButton)
    _process(app)
    capture = page.capture_worker
    assert isinstance(capture, FakeGameCaptureWorker)

    capture.running = False
    capture.done.emit(str(image))
    _process(app)

    assert page.btn_capture_game.isEnabled()
    assert page.image_path == image
    assert page.path_label.text() == str(image)
    assert isinstance(page.worker, FakeOfflineWorker)
    assert page.worker.image_path == str(image)
    assert page.worker.isRunning()
    assert page.status_label.text() == "识别中…"


def _map_template_report() -> dict:
    return {
        "summary": {
            "positive_total": 2,
            "positive_passed": 2,
            "negative_total": 1,
            "negative_passed": 1,
            "min_positive_score": 0.979383,
            "max_negative_score": 0.55547,
            "avg_elapsed_ms": 687.857,
            "all_passed": True,
        },
        "results": [
            {"kind": "positive", "path": "map.png", "scale": 1.0, "score": 0.999998,
             "passed": True, "elapsed_ms": 620.1},
            {"kind": "negative", "path": "world.png", "scale": 1.0, "score": 0.545902,
             "passed": True, "elapsed_ms": 758.0},
        ],
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    }


def test_map_template_gui_selects_images_and_starts_worker(diagnostic_page, monkeypatch) -> None:
    page, app = diagnostic_page
    dialogs = iter([
        (["D:/maps/a.png", "D:/maps/b.png"], ""),
        (["D:/world/c.png"], ""),
    ])
    monkeypatch.setattr(diagnostic_module.QFileDialog, "getOpenFileNames", lambda *args: next(dialogs))

    QTest.mouseClick(page.btn_map_positive, Qt.LeftButton)
    QTest.mouseClick(page.btn_map_negative, Qt.LeftButton)
    QTest.mouseClick(page.btn_map_verify, Qt.LeftButton)
    _process(app)

    assert page.map_positive_images == ["D:/maps/a.png", "D:/maps/b.png"]
    assert page.map_negative_images == ["D:/world/c.png"]
    assert isinstance(page.map_worker, FakeRealMapTemplateWorker)
    assert page.map_worker.positive_images == page.map_positive_images
    assert page.map_worker.negative_images == page.map_negative_images
    assert page.map_worker.min_score == 0.90
    assert page.map_worker.scales == [0.75, 1.0, 1.25]
    assert page.map_worker.isRunning()
    assert not page.btn_map_verify.isEnabled()
    assert "验证中" in page.map_status_label.text()


def test_map_template_gui_passes_custom_parameters(diagnostic_page) -> None:
    page, app = diagnostic_page
    page.map_positive_images = ["D:/maps/a.png"]
    page.map_threshold.setValue(0.95)
    page.map_scales.setText("0.5, 1.5")

    QTest.mouseClick(page.btn_map_verify, Qt.LeftButton)
    _process(app)

    assert page.map_worker.min_score == 0.95
    assert page.map_worker.scales == [0.5, 1.5]


def test_map_template_gui_rejects_invalid_scales_before_worker(diagnostic_page) -> None:
    page, app = diagnostic_page
    page.map_positive_images = ["D:/maps/a.png"]
    page.map_scales.setText("0.5,abc")

    QTest.mouseClick(page.btn_map_verify, Qt.LeftButton)
    _process(app)

    assert page.map_worker is None
    assert "缩放比例格式错误" in page.map_status_label.text()
    assert page.btn_map_verify.isEnabled()


def test_map_template_gui_renders_summary_table_and_saves_report(
    diagnostic_page, tmp_path, monkeypatch,
) -> None:
    page, app = diagnostic_page
    page.map_positive_images = ["D:/maps/a.png"]
    page.map_negative_images = ["D:/world/c.png"]
    QTest.mouseClick(page.btn_map_verify, Qt.LeftButton)
    _process(app)
    worker = page.map_worker
    worker.running = False
    worker.done.emit(_map_template_report())
    _process(app)

    assert page.btn_map_verify.isEnabled()
    assert page.btn_map_save.isEnabled()
    assert page.map_status_label.text() == "地图模板验证完成：全部通过"
    assert "地图正例 2/2" in page.map_summary_label.text()
    assert "非地图负例 1/1" in page.map_summary_label.text()
    assert "0.979383" in page.map_summary_label.text()
    assert "0.555470" in page.map_summary_label.text()
    assert page.map_results.rowCount() == 2
    assert page.map_results.item(0, 0).text() == "地图"
    assert page.map_results.item(1, 0).text() == "非地图"
    assert page.map_results.item(0, 4).text() == "通过"

    report_path = tmp_path / "map_report.json"
    monkeypatch.setattr(
        diagnostic_module.QFileDialog, "getSaveFileName",
        lambda *args: (str(report_path), ""),
    )
    QTest.mouseClick(page.btn_map_save, Qt.LeftButton)
    _process(app)
    saved = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved["mode"] == "offline_template_verification"
    assert saved["report"] == page.map_report
    assert saved["report"]["input_controller_created"] is False
    assert saved["report"]["keyboard_mouse_input_sent"] is False

    artifact = os.environ.get("ASTRALPILOT_MAP_TEMPLATE_GUI_ARTIFACT")
    if artifact:
        output = Path(artifact)
        output.parent.mkdir(parents=True, exist_ok=True)
        assert page.map_card.grab().save(str(output))


def test_map_template_gui_filters_failed_rows_and_counts(diagnostic_page) -> None:
    page, app = diagnostic_page
    report = _map_template_report()
    report["summary"]["all_passed"] = False
    report["summary"]["negative_passed"] = 0
    report["results"][1]["passed"] = False
    page.map_positive_images = ["D:/maps/a.png"]
    page.map_negative_images = ["D:/world/c.png"]
    QTest.mouseClick(page.btn_map_verify, Qt.LeftButton)
    _process(app)
    worker = page.map_worker
    worker.running = False
    worker.done.emit(report)
    _process(app)

    assert page.map_results.rowCount() == 2
    assert "共 2 项｜未通过 1 项｜当前显示 2 项" in page.map_count_label.text()

    QTest.mouseClick(page.map_failed_only, Qt.LeftButton)
    _process(app)
    assert page.map_results.rowCount() == 1
    assert page.map_results.item(0, 0).text() == "非地图"
    assert page.map_results.item(0, 4).text() == "未通过"
    assert "当前显示 1 项" in page.map_count_label.text()
    assert len(page.map_report["results"]) == 2

    artifact = os.environ.get("ASTRALPILOT_MAP_FILTER_GUI_ARTIFACT")
    if artifact:
        output = Path(artifact)
        output.parent.mkdir(parents=True, exist_ok=True)
        assert page.map_card.grab().save(str(output))

    QTest.mouseClick(page.map_failed_only, Qt.LeftButton)
    _process(app)
    assert page.map_results.rowCount() == 2


def test_map_template_gui_requires_positive_image(diagnostic_page) -> None:
    page, app = diagnostic_page
    QTest.mouseClick(page.btn_map_verify, Qt.LeftButton)
    _process(app)
    assert page.map_worker is None
    assert page.map_status_label.text() == "请先选择至少一张地图正例"
    assert page.btn_map_verify.isEnabled()


def test_map_template_gui_failure_is_visible_and_recovers(diagnostic_page) -> None:
    page, app = diagnostic_page
    page.map_positive_images = ["D:/maps/a.png"]
    QTest.mouseClick(page.btn_map_verify, Qt.LeftButton)
    _process(app)
    worker = page.map_worker
    worker.running = False
    worker.failed.emit("ValueError: bad image")
    _process(app)
    assert page.btn_map_verify.isEnabled()
    assert "地图模板验证失败：ValueError: bad image" in page.map_status_label.text()
