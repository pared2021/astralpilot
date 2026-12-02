import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from astralpilot.core.config import Config
from astralpilot.core.types import Rect, TemplateHit
from astralpilot.perception.assets import AssetStore
from scripts import capture_templates, verify_real_mode, verify_real_perception_loop, verify_real_preflight


@pytest.fixture
def sample(tmp_path):
    root = tmp_path / "templates"
    root.mkdir()
    (root / "thresholds.yaml").write_text("thresholds:\n  mock/test/button: 0.81\n", encoding="utf-8")
    image = np.zeros((1080, 1920, 3), np.uint8)
    image[100:160, 100:220] = np.random.default_rng(7).integers(0, 256, (60, 120, 3), dtype=np.uint8)
    region = Rect(100, 100, 120, 60)
    entry = capture_templates.save_template(image, region, root, "sign_in", "btn_sign", "签到", "签到", 0.92)
    path = tmp_path / "frame.png"
    cv2.imencode(".png", image)[1].tofile(str(path))
    return SimpleNamespace(root=root, image=image, region=region, entry=entry, path=path)


def test_real_travel_stories_assets_registered():
    root = Path(__file__).resolve().parents[1] / "assets" / "templates"
    store = AssetStore(root=root, namespaces=("real",))
    entry = store.get("real/phone_menu/btn_travel_stories_real")
    title = store.get("real/travel_stories/title_real")
    assert entry.kind == "button"
    assert entry.rect.center == (1345, 505)
    assert title.kind == "title"
    assert title.rect.center == (200, 65)
    assert entry.path.exists() and title.path.exists()


def test_real_task_entry_assets_registered():
    root = Path(__file__).resolve().parents[1] / "assets" / "templates"
    store = AssetStore(root=root, namespaces=("real",))
    entry = store.get("real/phone_menu/btn_tasks_real")
    title = store.get("real/task_menu/title_real")
    assert entry.kind == "button"
    assert entry.rect.center == (1635, 875)
    assert title.kind == "title"
    assert title.rect.center == (150, 65)
    tab2 = store.get("real/task_menu/tab_02_real")
    selected1 = store.get("real/task_menu/tab_01_selected_real")
    assert tab2.kind == "button"
    assert tab2.rect.center == (880, 50)
    assert selected1.kind == "icon"
    assert selected1.rect.center == (780, 50)
    tab3 = store.get("real/task_menu/tab_03_real")
    selected2 = store.get("real/task_menu/tab_02_selected_real")
    assert tab3.kind == "button"
    assert tab3.rect.center == (980, 50)
    assert selected2.kind == "icon"
    assert selected2.rect.center == (880, 52)
    tab4 = store.get("real/task_menu/tab_04_real")
    selected3 = store.get("real/task_menu/tab_03_selected_real")
    assert tab4.kind == "button"
    assert tab4.rect.center == (1080, 50)
    assert selected3.kind == "icon"
    assert selected3.rect.center == (980, 52)
    tab5 = store.get("real/task_menu/tab_05_real")
    selected4 = store.get("real/task_menu/tab_04_selected_real")
    assert tab5.kind == "button"
    assert tab5.rect.center == (1180, 50)
    assert selected4.kind == "icon"
    assert selected4.rect.center == (1080, 52)
    assert entry.path.exists() and title.path.exists()
    assert tab2.path.exists() and selected1.path.exists()
    assert tab3.path.exists() and selected2.path.exists()
    assert tab4.path.exists() and selected3.path.exists()
    assert tab5.path.exists() and selected4.path.exists()
    tab1 = store.get("real/task_menu/tab_01_real")
    item = store.get("real/task_menu/item_main_story_real")
    assert tab1.kind == "button"
    assert tab1.rect.center == (780, 50)
    assert item.kind == "text"
    assert item.rect.center == (410, 250)
    assert tab1.path.exists() and item.path.exists()


def test_capture_unique_samples_metadata_thresholds(sample):
    other = capture_templates.save_template(sample.image, sample.region, sample.root,
                                            "mail", "btn_claim", "领取", "领取", 0.93)
    latest = capture_templates.save_template(sample.image, sample.region, sample.root,
                                             "sign_in", "btn_sign", "签到", "签到", 0.94)
    assert sample.entry["path"] != latest["path"]
    assert Path(sample.entry["path"]).exists()
    asset = AssetStore(root=sample.root, namespaces=("real",)).get("real/sign_in/btn_sign")
    assert asset.threshold == 0.94
    assert asset.path == Path(latest["path"])
    assert asset.rect == sample.region
    np.testing.assert_array_equal(cv2.imdecode(np.fromfile(asset.path, np.uint8), cv2.IMREAD_COLOR),
                                  sample.region.crop(sample.image))
    index = capture_templates.read_yaml(sample.root / "real/index.yaml")
    assert len(index["templates"]) == 2
    assert other in index["templates"]
    thresholds = capture_templates.read_yaml(sample.root / "thresholds.yaml")["thresholds"]
    assert thresholds == {"mock/test/button": 0.81, "real/sign_in/btn_sign": 0.94, "real/mail/btn_claim": 0.93}


@pytest.mark.parametrize("region", [Rect(-1, 0, 20, 20), Rect(0, 0, 7, 20), Rect(1900, 0, 30, 20)])
def test_capture_rejects_invalid_region_before_writes(sample, region):
    before = set(sample.root.rglob("*"))
    with pytest.raises(ValueError):
        capture_templates.save_template(sample.image, region, sample.root, "sign_in", "btn_sign", "签到", "签到", 0.92)
    assert set(sample.root.rglob("*")) == before


@pytest.mark.parametrize("threshold", [0, -1, 1.1, float("nan"), float("inf")])
def test_capture_rejects_invalid_threshold(sample, threshold):
    with pytest.raises(ValueError):
        capture_templates.save_template(sample.image, sample.region, sample.root,
                                        "sign_in", "btn_sign", "签到", "签到", threshold)


def test_capture_rejects_path_traversal(sample):
    with pytest.raises(ValueError):
        capture_templates.save_template(sample.image, sample.region, sample.root,
                                        "../mock", "button", "签到", "签到", 0.9)


def test_capture_malformed_metadata_is_not_overwritten(sample):
    path = sample.root / "real/index.yaml"
    path.write_text("templates: wrong\n", encoding="utf-8")
    before = list(sample.root.rglob("*.png"))
    with pytest.raises(ValueError):
        capture_templates.save_template(sample.image, sample.region, sample.root,
                                        "sign_in", "btn_sign", "签到", "签到", 0.9)
    assert path.read_text(encoding="utf-8") == "templates: wrong\n"
    assert list(sample.root.rglob("*.png")) == before


def test_capture_index_write_failure_restores_thresholds(sample, monkeypatch):
    index = sample.root / "real/index.yaml"
    before_index = index.read_bytes()
    before_thresholds = capture_templates.read_yaml(sample.root / "thresholds.yaml")
    before_images = set(sample.root.rglob("*.png"))
    write_yaml = capture_templates.write_yaml

    def fail_index(path, data):
        if path == index:
            raise OSError("test write failure")
        write_yaml(path, data)

    monkeypatch.setattr(capture_templates, "write_yaml", fail_index)
    with pytest.raises(OSError, match="test write failure"):
        capture_templates.save_template(sample.image, sample.region, sample.root,
                                        "sign_in", "btn_sign", "签到", "签到", 0.95)
    assert index.read_bytes() == before_index
    assert capture_templates.read_yaml(sample.root / "thresholds.yaml") == before_thresholds
    assert set(sample.root.rglob("*.png")) == before_images


def _report(out):
    paths = list(out.glob("*/report.json"))
    assert len(paths) == 1
    return json.loads(paths[0].read_text(encoding="utf-8")), paths[0].parent


def test_real_preflight_missing_window_writes_report(tmp_path, monkeypatch):
    controller = Mock(side_effect=AssertionError("must not connect input"))
    capture = Mock(side_effect=AssertionError("must not capture without window"))
    monkeypatch.setattr("astralpilot.action.win32ctl.Win32Controller", controller)
    monkeypatch.setattr(verify_real_preflight, "set_dpi_awareness", Mock())
    monkeypatch.setattr(verify_real_preflight, "find_game_window", Mock(return_value=None))
    monkeypatch.setattr(verify_real_preflight, "WindowCapture", capture)
    out = tmp_path / "preflight"

    report, exit_code = verify_real_preflight.run_preflight(out, Config())

    assert exit_code == 2
    assert report["window_found"] is False
    assert report["capture_succeeded"] is False
    assert report["error_type"] == "GameWindowNotFoundError"
    assert report["input_controller_created"] is False
    assert report["keyboard_mouse_input_sent"] is False
    assert json.loads((out / "real_preflight_report.json").read_text(encoding="utf-8")) == report
    capture.assert_not_called()
    controller.assert_not_called()


def test_real_preflight_accepts_16_9_without_input(tmp_path, monkeypatch):
    window = SimpleNamespace(
        hwnd=4321, title="崩坏：星穹铁道", class_name="UnityWndClass",
        client_size=(1920, 1080), dpi_scale=1.0,
    )
    image = np.zeros((1080, 1920, 3), np.uint8)

    class FakeCapture:
        backend = "printwindow"

        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.window = window
            self.closed = False

        def open(self):
            return None

        def grab(self):
            return image.copy()

        def close(self):
            self.closed = True

    controller = Mock(side_effect=AssertionError("must not connect input"))
    monkeypatch.setattr("astralpilot.action.win32ctl.Win32Controller", controller)
    monkeypatch.setattr(verify_real_preflight, "set_dpi_awareness", Mock())
    monkeypatch.setattr(verify_real_preflight, "find_game_window", Mock(return_value=window))
    monkeypatch.setattr(verify_real_preflight, "WindowCapture", FakeCapture)
    monkeypatch.setattr(verify_real_preflight, "is_foreground", Mock(return_value=True))
    monkeypatch.setattr(verify_real_preflight, "is_iconic", Mock(return_value=False))
    monkeypatch.setattr(verify_real_preflight, "is_occluded", Mock(return_value=False))
    out = tmp_path / "preflight"

    report, exit_code = verify_real_preflight.run_preflight(out, Config())

    assert exit_code == 0
    assert report["window_found"] is True
    assert report["capture_succeeded"] is True
    assert report["width"] == 1920 and report["height"] == 1080
    assert report["backend"] == "printwindow"
    assert report["foreground"] is True
    assert report["input_controller_created"] is False
    assert report["keyboard_mouse_input_sent"] is False
    frame = Path(report["path"])
    assert hashlib.sha256(frame.read_bytes()).hexdigest() == report["sha256"]
    controller.assert_not_called()


def test_real_preflight_rejects_non_16_9(tmp_path, monkeypatch):
    window = SimpleNamespace(
        hwnd=4321, title="崩坏：星穹铁道", class_name="UnityWndClass",
        client_size=(1000, 1000), dpi_scale=1.0,
    )

    class FakeCapture:
        backend = "printwindow"

        def __init__(self, **kwargs):
            self.window = window
            self.closed = False

        def open(self):
            return None

        def grab(self):
            return np.zeros((1000, 1000, 3), np.uint8)

        def close(self):
            self.closed = True

    monkeypatch.setattr(verify_real_preflight, "set_dpi_awareness", Mock())
    monkeypatch.setattr(verify_real_preflight, "find_game_window", Mock(return_value=window))
    monkeypatch.setattr(verify_real_preflight, "WindowCapture", FakeCapture)
    monkeypatch.setattr(verify_real_preflight, "is_foreground", Mock(return_value=True))
    monkeypatch.setattr(verify_real_preflight, "is_iconic", Mock(return_value=False))
    monkeypatch.setattr(verify_real_preflight, "is_occluded", Mock(return_value=False))
    out = tmp_path / "preflight"

    report, exit_code = verify_real_preflight.run_preflight(out, Config())

    assert exit_code == 1
    assert report["window_found"] is True
    assert report["capture_succeeded"] is False
    assert report["error_type"] == "ValueError"
    assert "16:9" in report["error"]
    assert not list(out.glob("preflight_*.png"))
    assert json.loads((out / "real_preflight_report.json").read_text(encoding="utf-8")) == report


def test_real_preflight_waits_until_window_appears(tmp_path, monkeypatch):
    window = SimpleNamespace(
        hwnd=4321, title="崩坏：星穹铁道", class_name="UnityWndClass",
        client_size=(1920, 1080), dpi_scale=1.0,
    )

    class FakeCapture:
        backend = "printwindow"

        def __init__(self, **kwargs):
            self.window = window
            self.closed = False

        def open(self):
            return None

        def grab(self):
            return np.zeros((1080, 1920, 3), np.uint8)

        def close(self):
            self.closed = True

    find = Mock(side_effect=[None, None, window])
    sleep = Mock()
    monkeypatch.setattr(verify_real_preflight, "set_dpi_awareness", Mock())
    monkeypatch.setattr(verify_real_preflight, "find_game_window", find)
    monkeypatch.setattr(verify_real_preflight, "WindowCapture", FakeCapture)
    monkeypatch.setattr(verify_real_preflight, "is_foreground", Mock(return_value=True))
    monkeypatch.setattr(verify_real_preflight, "is_iconic", Mock(return_value=False))
    monkeypatch.setattr(verify_real_preflight, "is_occluded", Mock(return_value=False))
    monkeypatch.setattr(verify_real_preflight.time, "sleep", sleep)
    out = tmp_path / "preflight"

    report, exit_code = verify_real_preflight.run_preflight(
        out, Config(), wait_seconds=5.0, interval_seconds=0.1,
    )

    assert exit_code == 0
    assert report["capture_succeeded"] is True
    assert [item["window_found"] for item in report["attempts"]] == [False, False, True]
    assert find.call_count == 3
    assert sleep.call_count == 2
    assert report["wait_seconds"] == 5.0
    assert report["interval_seconds"] == 0.1
    assert json.loads((out / "real_preflight_report.json").read_text(encoding="utf-8")) == report


def test_real_preflight_timeout_preserves_all_attempts(tmp_path, monkeypatch):
    clock = {"now": 0.0}
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        clock["now"] += seconds

    monkeypatch.setattr(verify_real_preflight, "set_dpi_awareness", Mock())
    monkeypatch.setattr(verify_real_preflight, "find_game_window", Mock(return_value=None))
    monkeypatch.setattr(verify_real_preflight.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(verify_real_preflight.time, "sleep", sleep)
    out = tmp_path / "preflight"

    report, exit_code = verify_real_preflight.run_preflight(
        out, Config(), wait_seconds=0.25, interval_seconds=0.1,
    )

    assert exit_code == 2
    assert len(report["attempts"]) == 4
    assert all(item["window_found"] is False for item in report["attempts"])
    assert sleeps == pytest.approx([0.1, 0.1, 0.05])
    assert report["finished_at"]
    assert json.loads((out / "real_preflight_report.json").read_text(encoding="utf-8")) == report


@pytest.mark.parametrize(
    ("wait_seconds", "interval_seconds"),
    [(-1.0, 0.5), (0.0, 0.0), (float("nan"), 0.5), (0.0, float("inf"))],
)
def test_real_preflight_rejects_invalid_wait_parameters(
    tmp_path, wait_seconds, interval_seconds,
):
    with pytest.raises(ValueError):
        verify_real_preflight.run_preflight(
            tmp_path / "preflight", Config(),
            wait_seconds=wait_seconds,
            interval_seconds=interval_seconds,
        )


def test_real_preflight_retries_capture_until_success(tmp_path, monkeypatch):
    window = SimpleNamespace(
        hwnd=4321, title="崩坏：星穹铁道", class_name="UnityWndClass",
        client_size=(1920, 1080), dpi_scale=1.0,
    )
    state = {"created": 0}

    class FakeCapture:
        backend = "printwindow"

        def __init__(self, **kwargs):
            state["created"] += 1
            self.index = state["created"]
            self.window = window

        def open(self):
            return None

        def grab(self):
            if self.index == 1:
                raise RuntimeError("fixture grab failed")
            return np.zeros((1080, 1920, 3), np.uint8)

        def close(self):
            return None

    sleep = Mock()
    monkeypatch.setattr(verify_real_preflight, "set_dpi_awareness", Mock())
    monkeypatch.setattr(verify_real_preflight, "find_game_window", Mock(return_value=window))
    monkeypatch.setattr(verify_real_preflight, "WindowCapture", FakeCapture)
    monkeypatch.setattr(verify_real_preflight, "is_foreground", Mock(return_value=True))
    monkeypatch.setattr(verify_real_preflight, "is_iconic", Mock(return_value=False))
    monkeypatch.setattr(verify_real_preflight, "is_occluded", Mock(return_value=False))
    monkeypatch.setattr(verify_real_preflight.time, "sleep", sleep)
    out = tmp_path / "preflight"

    report, exit_code = verify_real_preflight.run_preflight(
        out, Config(), capture_attempt_limit=3, interval_seconds=0.1,
    )

    assert exit_code == 0
    assert report["capture_succeeded"] is True
    assert len(report["capture_attempts"]) == 2
    assert report["capture_attempts"][0]["error_type"] == "RuntimeError"
    assert report["capture_attempts"][1]["succeeded"] is True
    assert state["created"] == 2
    sleep.assert_called_once_with(0.1)
    assert "error_type" not in report
    assert json.loads((out / "real_preflight_report.json").read_text(encoding="utf-8")) == report


def test_real_preflight_capture_retry_exhaustion(tmp_path, monkeypatch):
    window = SimpleNamespace(
        hwnd=4321, title="崩坏：星穹铁道", class_name="UnityWndClass",
        client_size=(1920, 1080), dpi_scale=1.0,
    )

    class FakeCapture:
        backend = "printwindow"

        def __init__(self, **kwargs):
            self.window = window

        def open(self):
            return None

        def grab(self):
            raise RuntimeError("fixture grab failed")

        def close(self):
            return None

    sleep = Mock()
    monkeypatch.setattr(verify_real_preflight, "set_dpi_awareness", Mock())
    monkeypatch.setattr(verify_real_preflight, "find_game_window", Mock(return_value=window))
    monkeypatch.setattr(verify_real_preflight, "WindowCapture", FakeCapture)
    monkeypatch.setattr(verify_real_preflight, "is_foreground", Mock(return_value=True))
    monkeypatch.setattr(verify_real_preflight, "is_iconic", Mock(return_value=False))
    monkeypatch.setattr(verify_real_preflight, "is_occluded", Mock(return_value=False))
    monkeypatch.setattr(verify_real_preflight.time, "sleep", sleep)
    out = tmp_path / "preflight"

    report, exit_code = verify_real_preflight.run_preflight(
        out, Config(), capture_attempt_limit=2, interval_seconds=0.1,
    )

    assert exit_code == 1
    assert report["window_found"] is True
    assert report["capture_succeeded"] is False
    assert len(report["capture_attempts"]) == 2
    assert all(item["error_type"] == "RuntimeError" for item in report["capture_attempts"])
    assert report["error_type"] == "RuntimeError"
    assert not list(out.glob("preflight_*.png"))
    sleep.assert_called_once_with(0.1)
    assert json.loads((out / "real_preflight_report.json").read_text(encoding="utf-8")) == report


@pytest.mark.parametrize("capture_attempt_limit", [0, -1, True])
def test_real_preflight_rejects_invalid_capture_attempt_limit(tmp_path, capture_attempt_limit):
    with pytest.raises(ValueError, match="capture_attempt_limit"):
        verify_real_preflight.run_preflight(
            tmp_path / "preflight", Config(), capture_attempt_limit=capture_attempt_limit,
        )


@pytest.mark.parametrize("override", [False, True])
def test_real_preflight_cli_resolves_config_defaults(
    tmp_path, monkeypatch, capsys, override,
):
    config_path = tmp_path / "config.yaml"
    cfg = Config({
        "game": {
            "preflight_wait_seconds": 1.5,
            "preflight_interval_seconds": 0.2,
            "preflight_capture_attempts": 2,
        },
    }, path=config_path)
    cfg.save()
    runner = Mock(return_value=({"window_found": False}, 2))
    monkeypatch.setattr(verify_real_preflight, "run_preflight", runner)
    argv = ["--config", str(config_path), "--out-dir", str(tmp_path / "out")]
    if override:
        argv.extend(["--wait-seconds", "0.25", "--interval-seconds", "0.05", "--capture-attempts", "4"])

    exit_code = verify_real_preflight.main(argv)

    assert exit_code == 2
    args, kwargs = runner.call_args
    assert args[1].get("game.preflight_wait_seconds") == 1.5
    assert kwargs["wait_seconds"] == (0.25 if override else 1.5)
    assert kwargs["interval_seconds"] == (0.05 if override else 0.2)
    assert kwargs["capture_attempt_limit"] == (4 if override else 2)
    capsys.readouterr()


class _FakeSignal:
    def __init__(self):
        self.callbacks = []

    def connect(self, callback):
        self.callbacks.append(callback)

    def emit(self, value):
        for callback in self.callbacks:
            callback(value)


def _fake_perception_worker(decision):
    class FakeWorker:
        def __init__(self, cfg, image_path, task_id):
            self.done = _FakeSignal()
            self.failed = _FakeSignal()

        def run(self):
            self.done.emit({
                "primary": "battle",
                "confidence": 1.0,
                "known": True,
                "templates": [],
                "ocr": [],
                "decision": decision,
            })

    return FakeWorker


def test_real_perception_loop_fixture_is_dry_run(sample, tmp_path, monkeypatch):
    decision = {"task_id": "daily", "dry_run": True, "input_sent": False, "action": {"kind": "noop"}}
    monkeypatch.setattr(
        verify_real_perception_loop, "OfflinePerceptionWorker",
        _fake_perception_worker(decision),
    )
    controller = Mock(side_effect=AssertionError("must not create input controller"))
    monkeypatch.setattr("astralpilot.action.win32ctl.Win32Controller", controller)
    out = tmp_path / "loop"

    report, exit_code = verify_real_perception_loop.run_loop(
        out, Config(), fixture_image=sample.path,
    )

    assert exit_code == 0
    assert report["capture_source"] == "fixture"
    assert report["real_game_connected"] is False
    assert report["dry_run"] is True
    assert report["input_sent"] is False
    assert report["input_controller_created"] is False
    assert report["keyboard_mouse_input_sent"] is False
    assert report["coordinate_contract"] == {
        "recognition_space": "logical",
        "logical_size": [1920, 1080],
        "capture_size": [1920, 1080],
        "rect_fields": ["templates", "ocr"],
        "real_input_conversion": "Frame.to_real",
    }
    assert Path(report["annotated_path"]).is_file()
    assert json.loads((out / "real_perception_loop_report.json").read_text(encoding="utf-8")) == report
    controller.assert_not_called()


def test_real_perception_loop_rerun_keeps_previous_annotated_image(sample, tmp_path, monkeypatch):
    decision = {"task_id": "daily", "dry_run": True, "input_sent": False, "action": {"kind": "noop"}}
    monkeypatch.setattr(
        verify_real_perception_loop, "OfflinePerceptionWorker",
        _fake_perception_worker(decision),
    )
    out = tmp_path / "loop"

    first, first_code = verify_real_perception_loop.run_loop(
        out, Config(), fixture_image=sample.path,
    )
    second, second_code = verify_real_perception_loop.run_loop(
        out, Config(), fixture_image=sample.path,
    )

    assert first_code == second_code == 0
    assert first["annotated_path"] != second["annotated_path"]
    assert Path(first["annotated_path"]).is_file()
    assert Path(second["annotated_path"]).is_file()


def test_real_perception_loop_rejects_out_of_logical_bounds(sample, tmp_path, monkeypatch):
    class FakeWorker:
        def __init__(self, cfg, image_path, task_id):
            self.done = _FakeSignal()
            self.failed = _FakeSignal()

        def run(self):
            self.done.emit({
                "primary": "map",
                "confidence": 1.0,
                "known": True,
                "templates": [],
                "ocr": [{"text": "bad", "score": 0.99, "rect": [1900, 1000, 100, 100]}],
                "decision": {"task_id": "daily", "dry_run": True, "input_sent": False},
            })

    monkeypatch.setattr(verify_real_perception_loop, "OfflinePerceptionWorker", FakeWorker)
    report, exit_code = verify_real_perception_loop.run_loop(
        tmp_path / "loop", Config(), fixture_image=sample.path,
    )

    assert exit_code == 1
    assert report["error_type"] == "RuntimeError"
    assert "逻辑坐标范围" in report["error"]
    assert report["input_sent"] is False


@pytest.mark.parametrize("size,expected_exit", [((1365, 768), 0), ((1024, 768), 1)])
def test_real_perception_loop_fixture_aspect_tolerance(tmp_path, monkeypatch, size, expected_exit):
    decision = {"task_id": "daily", "dry_run": True, "input_sent": False, "action": {"kind": "noop"}}
    monkeypatch.setattr(
        verify_real_perception_loop, "OfflinePerceptionWorker",
        _fake_perception_worker(decision),
    )
    width, height = size
    path = tmp_path / "frame.png"
    cv2.imencode(".png", np.zeros((height, width, 3), np.uint8))[1].tofile(str(path))

    report, exit_code = verify_real_perception_loop.run_loop(
        tmp_path / "loop", Config(), fixture_image=path,
    )

    assert exit_code == expected_exit
    if expected_exit == 0:
        assert report["preflight"]["width"] == width
        assert report["preflight"]["height"] == height
        assert report["input_sent"] is False
    else:
        assert report["error_type"] == "ValueError"
        assert "16:9" in report["error"]


def test_real_perception_loop_missing_window_skips_perception(tmp_path, monkeypatch):
    preflight = {"error_type": "GameWindowNotFoundError", "error": "missing"}
    monkeypatch.setattr(verify_real_perception_loop, "run_preflight", Mock(return_value=(preflight, 2)))
    worker = Mock(side_effect=AssertionError("must not perceive without capture"))
    monkeypatch.setattr(verify_real_perception_loop, "OfflinePerceptionWorker", worker)
    out = tmp_path / "loop"

    report, exit_code = verify_real_perception_loop.run_loop(
        out, Config(), wait_seconds=0.0,
    )

    assert exit_code == 2
    assert report["real_game_connected"] is False
    assert report["error_type"] == "GameWindowNotFoundError"
    assert "perception" not in report
    worker.assert_not_called()


def test_real_perception_loop_all_tasks_share_perception(sample, tmp_path, monkeypatch):
    state = {"created": 0}
    decisions = {
        task_id: {"task_id": task_id, "dry_run": True, "input_sent": False,
                  "action": {"kind": "noop"}}
        for task_id in verify_real_perception_loop.OFFLINE_TASK_IDS
    }

    class FakeWorker:
        def __init__(self, cfg, image_path, task_id):
            state["created"] += 1
            self.done = _FakeSignal()
            self.failed = _FakeSignal()

        def run(self):
            self.done.emit({
                "primary": "battle",
                "confidence": 1.0,
                "known": True,
                "templates": [],
                "ocr": [],
                "decision": None,
                "decisions": decisions,
            })

    monkeypatch.setattr(verify_real_perception_loop, "OfflinePerceptionWorker", FakeWorker)
    out = tmp_path / "loop"

    report, exit_code = verify_real_perception_loop.run_loop(
        out, Config(), task_id="all", fixture_image=sample.path,
    )

    assert exit_code == 0
    assert state["created"] == 1
    assert set(report["decisions"]) == set(verify_real_perception_loop.OFFLINE_TASK_IDS)
    assert all(item["dry_run"] and not item["input_sent"] for item in report["decisions"].values())
    assert report["decision"] is None
    assert report["input_sent"] is False


def test_real_perception_loop_rejects_input_decision(sample, tmp_path, monkeypatch):
    decision = {"task_id": "daily", "dry_run": False, "input_sent": True}
    monkeypatch.setattr(
        verify_real_perception_loop, "OfflinePerceptionWorker",
        _fake_perception_worker(decision),
    )
    out = tmp_path / "loop"

    report, exit_code = verify_real_perception_loop.run_loop(
        out, Config(), fixture_image=sample.path,
    )

    assert exit_code == 1
    assert report["error_type"] == "RuntimeError"
    assert "DRY-RUN" in report["error"]
    assert report["input_sent"] is False


def test_verify_offline_coordinates_no_input(sample, tmp_path, monkeypatch):
    controller = Mock(side_effect=AssertionError("must not connect input"))
    capture = Mock(side_effect=AssertionError("must not capture game"))
    monkeypatch.setattr("astralpilot.action.win32ctl.Win32Controller", controller)
    monkeypatch.setattr("astralpilot.capture.window.WindowCapture", capture)
    out = tmp_path / "verify"
    assert verify_real_mode.main(["--image", str(sample.path), "--assets-root", str(sample.root),
                                 "--out", str(out)]) == 0
    report, directory = _report(out)
    assert report["logical_xy"] == [160, 130]
    assert report["client_xy"] == [160, 130]
    assert not report["click_attempted"]
    assert (directory / "before.png").exists()
    assert (directory / "matched.png").exists()
    assert not (directory / "after.png").exists()
    capture.assert_not_called()
    controller.assert_not_called()


@pytest.mark.parametrize("hits", [0, 2])
def test_verify_rejects_missing_or_ambiguous_match(sample, tmp_path, hits):
    image = np.zeros_like(sample.image)
    if hits:
        template = sample.region.crop(sample.image)
        image[100:160, 100:220] = template
        image[100:160, 300:420] = template
    cv2.imencode(".png", image)[1].tofile(str(sample.path))
    out = tmp_path / "verify"
    assert verify_real_mode.main(["--image", str(sample.path), "--assets-root", str(sample.root),
                                 "--rect", "0", "0", "500", "300", "--out", str(out)]) == 1
    report, _ = _report(out)
    assert "需要唯一命中" in report["error"]
    assert not report["click_attempted"]


def test_verify_collapses_overlapping_match_boxes(sample, tmp_path, monkeypatch):
    hits = [
        TemplateHit(template_id="real/sign_in/btn_sign", rect=Rect(100, 100, 120, 60), score=0.99),
        TemplateHit(template_id="real/sign_in/btn_sign", rect=Rect(101, 100, 120, 60), score=0.98),
    ]
    monkeypatch.setattr(
        verify_real_mode.TemplateMatcher, "match_one",
        lambda self, *args, **kwargs: hits,
    )
    out = tmp_path / "verify"

    assert verify_real_mode.main([
        "--image", str(sample.path), "--assets-root", str(sample.root),
        "--out", str(out),
    ]) == 0
    report, _ = _report(out)
    assert report["match_ok"] is True
    assert report["score"] == 0.99
    assert report["logical_xy"] == [160, 130]


@pytest.mark.parametrize("flags", [
    ["--image", "missing.png", "--click"], ["--wait", "nan"],
    ["--after-delay", "-1"], ["--template", "mock/sign_in/btn_sign"],
    ["--capture-only", "--click"], ["--template", "real/../btn_sign"],
    ["--perceive", "--click"], ["--perceive", "--capture-only"],
    ["--background", "--click"], ["--image", "missing.png", "--background"],
    ["--perceive", "--rect", "0", "0", "100", "100"],
    ["--expect-template", "real/sign_in/btn_sign"],
    ["--click", "--image", "missing.png", "--expect-absent", "real/sign_in/btn_sign"],
    ["--click", "--expect-template", "real/sign_in/btn_sign", "--expect-absent", "real/sign_in/btn_sign"],
    ["--key", "esc"],
    ["--key", "bad key", "--expect-template", "real/sign_in/btn_sign"],
    ["--key", "esc", "--image", "missing.png", "--expect-template", "real/sign_in/btn_sign"],
    ["--key", "esc", "--background", "--expect-template", "real/sign_in/btn_sign"],
    ["--key", "esc", "--rect", "0", "0", "100", "100", "--expect-template", "real/sign_in/btn_sign"],
    ["--scroll", "3"],
    ["--scroll", "0", "--scroll-at", "400", "600", "--expect-template", "real/sign_in/btn_sign"],
    ["--scroll", "3", "--scroll-at", "2000", "600", "--expect-template", "real/sign_in/btn_sign"],
    ["--scroll", "3", "--scroll-at", "400", "600"],
    ["--scroll", "3", "--image", "missing.png", "--scroll-at", "400", "600",
     "--expect-template", "real/sign_in/btn_sign"],
])
def test_verify_rejects_unsafe_arguments(flags):
    with pytest.raises(SystemExit) as exc:
        verify_real_mode.main(flags)
    assert exc.value.code == 2


@pytest.fixture
def live(sample, monkeypatch):
    capture = Mock()
    capture.hwnd = 123
    capture.client_origin = (40, 50)
    capture.window.client = (40, 50, 1960, 1130)
    capture.grab.return_value = sample.image.copy()
    capture.refresh_window.return_value = True
    guard = Mock()
    guard.start.return_value = True
    guard.can_act.return_value = (True, "")
    hotkey = Mock()
    hotkey.start.return_value = True
    controller = Mock()
    controller.send.return_value = SimpleNamespace(ok=True, delivered=True, error="")
    capture_type = Mock(return_value=capture)
    hotkey_type = Mock(return_value=hotkey)
    controller_type = Mock(return_value=controller)
    foreground = Mock(return_value=True)
    monkeypatch.setattr("astralpilot.capture.window.WindowCapture", capture_type)
    monkeypatch.setattr("astralpilot.capture.window.is_foreground", foreground)
    monkeypatch.setattr("astralpilot.capture.window.is_iconic", Mock(return_value=False))
    monkeypatch.setattr("astralpilot.capture.window.is_occluded", Mock(return_value=False))
    monkeypatch.setattr("astralpilot.action.guard.HumanPresenceGuard", Mock(return_value=guard))
    monkeypatch.setattr("astralpilot.action.hotkey.HotkeyListener", hotkey_type)
    monkeypatch.setattr("astralpilot.action.win32ctl.Win32Controller", controller_type)
    return SimpleNamespace(capture=capture, guard=guard, hotkey=hotkey, controller=controller,
                           capture_type=capture_type, controller_type=controller_type,
                           hotkey_type=hotkey_type, foreground=foreground)


@pytest.mark.parametrize("offline", [False, True])
def test_capture_only_requires_no_assets_or_input(sample, live, tmp_path, monkeypatch, offline):
    assets = Mock(side_effect=AssertionError("capture-only must not load assets"))
    monkeypatch.setattr(verify_real_mode, "AssetStore", assets)
    out = tmp_path / "capture"
    flags = ["--image", str(sample.path)] if offline else []
    assert verify_real_mode.main(["--capture-only", "--wait", "0", "--out", str(out), *flags]) == 0
    report, directory = _report(out)
    assert report["capture_only"] and report["capture_ok"]
    assert not report["match_ok"] and not report["click_attempted"]
    assert report["template"] is None
    assert (report["width"], report["height"]) == (1920, 1080)
    assert (directory / "before.png").exists()
    assert (directory / "region.png").exists()
    assert not (directory / "matched.png").exists()
    assets.assert_not_called()
    live.controller_type.assert_not_called()
    live.guard.start.assert_not_called()


def _perception_result():
    return {
        "primary": "sign_in",
        "confidence": 0.97,
        "known": True,
        "templates": [{"template_id": "real/sign_in/title", "score": 0.99,
                       "rect": [100, 100, 120, 60]}],
        "ocr": [{"text": "签到", "score": 0.95, "rect": [100, 100, 120, 60]}],
    }


def test_perceive_offline_reports_without_input(sample, tmp_path, monkeypatch):
    runner = Mock(return_value=_perception_result())
    monkeypatch.setattr(verify_real_mode, "run_real_perception", runner)
    controller = Mock(side_effect=AssertionError("must not connect input"))
    capture = Mock(side_effect=AssertionError("must not capture game"))
    monkeypatch.setattr("astralpilot.action.win32ctl.Win32Controller", controller)
    monkeypatch.setattr("astralpilot.capture.window.WindowCapture", capture)
    out = tmp_path / "perceive"
    assert verify_real_mode.main([
        "--perceive", "--image", str(sample.path), "--assets-root", str(sample.root),
        "--nn-device", "cpu", "--out", str(out),
    ]) == 0
    report, directory = _report(out)
    assert report["perceive"] and report["capture_ok"]
    assert report["perception"]["primary"] == "sign_in"
    assert not report["click_requested"] and not report["click_attempted"]
    assert (directory / "perception.png").exists()
    assert not (directory / "after.png").exists()
    assert runner.call_args.args[2] == "cpu"
    capture.assert_not_called()
    controller.assert_not_called()


def test_perceive_backend_capture_skips_hotkey_and_foreground(sample, live, tmp_path, monkeypatch):
    runner = Mock(return_value=_perception_result())
    monkeypatch.setattr(verify_real_mode, "run_real_perception", runner)
    out = tmp_path / "perceive"
    assert verify_real_mode.main([
        "--perceive", "--background", "--assets-root", str(sample.root),
        "--nn-device", "cpu", "--out", str(out),
    ]) == 0
    report, _ = _report(out)
    assert report["background"] and report["perception"]["primary"] == "sign_in"
    assert live.capture_type.call_args.kwargs["background"] is True
    assert live.capture_type.call_args.kwargs["backend"] == "printwindow"
    live.hotkey_type.assert_not_called()
    live.foreground.assert_not_called()
    live.controller_type.assert_not_called()
    live.guard.start.assert_not_called()
    live.capture.close.assert_called_once()


@pytest.mark.parametrize("screen,name,kind", [("mail", "btn_claim_all", "button"),
                                             ("assign", "title", "title")])
def test_verify_mail_and_assign_readonly_templates(sample, live, tmp_path, screen, name, kind):
    capture_templates.save_template(sample.image, sample.region, sample.root, screen, name,
                                    "领取", "领取", 0.92, kind=kind)
    out = tmp_path / "verify"
    assert verify_real_mode.main(["--image", str(sample.path), "--template", f"real/{screen}/{name}",
                                 "--assets-root", str(sample.root), "--out", str(out)]) == 0
    report, _ = _report(out)
    assert report["match_ok"]
    live.controller_type.assert_not_called()


def test_click_rejects_title_template_before_capture(sample, live, tmp_path):
    capture_templates.save_template(sample.image, sample.region, sample.root, "assign", "title",
                                    "派遣", "派遣", 0.92, kind="title")
    out = tmp_path / "verify"
    assert verify_real_mode.main(["--click", "--template", "real/assign/title",
                                 "--assets-root", str(sample.root), "--out", str(out)]) == 1
    assert "button" in _report(out)[0]["error"]
    live.capture.open.assert_not_called()


def test_real_perception_runner_reuses_components(monkeypatch):
    store = Mock()
    store.stats.return_value = {"templates": 1, "missing_files": []}
    graph = Mock()
    engine = Mock()
    engine.perceive.return_value = SimpleNamespace(
        nn=None, templates=[], texts=[], elapsed_ms={},
    )
    engine.report.return_value = {}
    estimate = SimpleNamespace(
        primary="unknown", screen_id="unknown", confidence=0.1, known=False,
        reason="unknown", sources={}, candidates=[],
    )
    estimator = Mock()
    estimator.estimate.return_value = estimate
    nn = Mock()
    nn.info.return_value = {"ready": True}
    store_type = Mock(return_value=store)
    matcher_type = Mock()
    ocr_type = Mock()
    nn_type = Mock(return_value=nn)
    engine_type = Mock(return_value=engine)
    estimator_type = Mock(return_value=estimator)
    graph_type = Mock(return_value=graph)
    monkeypatch.setattr(verify_real_mode, "AssetStore", store_type)
    monkeypatch.setattr("astralpilot.cognition.screens.ScreenGraph.from_yaml", graph_type)
    monkeypatch.setattr("astralpilot.perception.matcher.TemplateMatcher", matcher_type)
    monkeypatch.setattr("astralpilot.perception.ocr.OcrEngine", ocr_type)
    monkeypatch.setattr("astralpilot.perception.uinet.infer.UiNetPredictor", nn_type)
    monkeypatch.setattr("astralpilot.perception.fusion.PerceptionEngine", engine_type)
    monkeypatch.setattr("astralpilot.cognition.state.StateEstimator", estimator_type)

    runner = verify_real_mode.RealPerceptionRunner("assets/templates", "cpu")
    loaded_paths = graph_type.call_args.args[0]
    assert any(path.name == "real_light_cone_detail.yaml" for path in loaded_paths)
    frame = SimpleNamespace(logical=np.zeros((1080, 1920, 3), np.uint8))
    first = runner.perceive(frame)
    second = runner.perceive(frame)

    assert first["screen_id"] == second["screen_id"] == "unknown"
    assert engine.perceive.call_count == 2
    assert estimator.estimate.call_count == 2
    assert store_type.call_count == 1
    assert matcher_type.call_count == 1
    assert ocr_type.call_count == 1
    assert nn_type.call_count == 1
    assert engine_type.call_count == 1
    assert estimator_type.call_count == 1


def test_verify_live_default_is_read_only(sample, live, tmp_path):
    out = tmp_path / "verify"
    assert verify_real_mode.main(["--assets-root", str(sample.root), "--wait", "0", "--out", str(out)]) == 0
    live.controller_type.assert_not_called()
    live.guard.start.assert_not_called()
    live.capture.close.assert_called_once()
    live.hotkey.stop.assert_called_once()


def test_verify_exactly_one_click_and_after_screenshot(sample, live, tmp_path):
    out = tmp_path / "verify"
    assert verify_real_mode.main(["--assets-root", str(sample.root), "--click", "--wait", "0",
                                 "--after-delay", "0", "--out", str(out)]) == 0
    live.controller.send.assert_called_once()
    action = live.controller.send.call_args.args[0]
    assert (action.x, action.y) == (160, 130)
    assert live.controller.target_hwnd == 123
    live.controller_type.assert_called_once_with(humanize=True, jitter_px=0, require_foreground=True)
    report, directory = _report(out)
    assert report["click_ok"]
    assert report["screen_xy"] == [200, 180]
    assert (directory / "after.png").exists()
    live.guard.stop.assert_called_once()
    live.controller.close.assert_called_once()
    live.capture.close.assert_called_once()


def test_verify_click_requires_unique_postcondition_match(sample, live, tmp_path):
    live.capture.grab.side_effect = [sample.image.copy(), sample.image.copy()]
    out = tmp_path / "verify"
    assert verify_real_mode.main([
        "--assets-root", str(sample.root), "--click", "--wait", "0", "--after-delay", "0",
        "--expect-template", "real/sign_in/btn_sign", "--out", str(out),
    ]) == 0
    report, _ = _report(out)
    assert report["action_verified"] is True
    assert report["postcondition"]["mode"] == "present"
    assert report["postcondition"]["hit_count"] == 1
    assert report["postcondition"]["best_score"] == 1.0


def test_verify_click_requires_postcondition_absence(sample, live, tmp_path):
    live.capture.grab.side_effect = [sample.image.copy(), np.zeros_like(sample.image)]
    out = tmp_path / "verify"
    assert verify_real_mode.main([
        "--assets-root", str(sample.root), "--click", "--wait", "0", "--after-delay", "0",
        "--expect-absent", "real/sign_in/btn_sign", "--out", str(out),
    ]) == 0
    report, _ = _report(out)
    assert report["action_verified"] is True
    assert report["postcondition"]["mode"] == "absent"
    assert report["postcondition"]["hit_count"] == 0


def test_verify_click_fails_when_postcondition_is_missing(sample, live, tmp_path):
    live.capture.grab.side_effect = [sample.image.copy(), np.zeros_like(sample.image)]
    out = tmp_path / "verify"
    assert verify_real_mode.main([
        "--assets-root", str(sample.root), "--click", "--wait", "0", "--after-delay", "0",
        "--expect-template", "real/sign_in/btn_sign", "--out", str(out),
    ]) == 1
    report, _ = _report(out)
    assert report["click_ok"] is True
    assert report["action_verified"] is False
    assert report["postcondition"]["hit_count"] == 0
    assert "点击后校验失败" in report["error"]


def test_verify_key_sends_once_and_verifies_postcondition(sample, live, tmp_path):
    live.capture.grab.side_effect = [sample.image.copy(), sample.image.copy()]
    out = tmp_path / "verify"
    assert verify_real_mode.main([
        "--assets-root", str(sample.root), "--key", "esc", "--wait", "0", "--after-delay", "0",
        "--expect-template", "real/sign_in/btn_sign", "--out", str(out),
    ]) == 0
    live.controller.send.assert_called_once()
    action = live.controller.send.call_args.args[0]
    assert action.kind.value == "key"
    assert action.key == "esc"
    report, directory = _report(out)
    assert report["template"] is None
    assert report["key_requested"] == "esc"
    assert report["key_attempted"] is True
    assert report["key_ok"] is True
    assert report["match_ok"] is False
    assert report["action_verified"] is True
    assert report["postcondition"]["hit_count"] == 1
    assert (directory / "after.png").exists()
    assert not (directory / "matched.png").exists()


def test_verify_key_fails_when_postcondition_is_missing(sample, live, tmp_path):
    live.capture.grab.side_effect = [sample.image.copy(), np.zeros_like(sample.image)]
    out = tmp_path / "verify"
    assert verify_real_mode.main([
        "--assets-root", str(sample.root), "--key", "esc", "--wait", "0", "--after-delay", "0",
        "--expect-template", "real/sign_in/btn_sign", "--out", str(out),
    ]) == 1
    report, _ = _report(out)
    assert report["key_ok"] is True
    assert report["action_verified"] is False
    assert report["postcondition"]["hit_count"] == 0
    assert "按键后校验失败" in report["error"]


def test_verify_key_guard_blocks_input(sample, live, tmp_path):
    live.guard.can_act.return_value = (False, "human active")
    out = tmp_path / "verify"
    assert verify_real_mode.main([
        "--assets-root", str(sample.root), "--key", "esc", "--wait", "0",
        "--expect-template", "real/sign_in/btn_sign", "--out", str(out),
    ]) == 1
    live.controller.send.assert_not_called()
    assert "控制守卫拒绝输入" in _report(out)[0]["error"]


def test_verify_scroll_moves_sends_once_and_verifies_postcondition(sample, live, tmp_path):
    live.controller.to_device.return_value = (440, 650)
    live.capture.grab.side_effect = [sample.image.copy(), sample.image.copy()]
    out = tmp_path / "verify"
    assert verify_real_mode.main([
        "--assets-root", str(sample.root), "--scroll", "5", "--scroll-at", "400", "600",
        "--wait", "0", "--after-delay", "0", "--expect-template", "real/sign_in/btn_sign",
        "--out", str(out),
    ]) == 0
    live.controller.move_to.assert_called_once_with(440, 650, precise=True)
    live.controller.send.assert_called_once()
    action = live.controller.send.call_args.args[0]
    assert action.kind.value == "scroll"
    assert action.amount == 5
    report, directory = _report(out)
    assert report["template"] is None
    assert report["scroll_requested"] == 5
    assert report["scroll_at"] == [400, 600]
    assert report["scroll_attempted"] is True
    assert report["scroll_ok"] is True
    assert report["action_verified"] is True
    assert (directory / "after.png").exists()


def test_verify_scroll_guard_blocks_input(sample, live, tmp_path):
    live.guard.can_act.return_value = (False, "human active")
    out = tmp_path / "verify"
    assert verify_real_mode.main([
        "--assets-root", str(sample.root), "--scroll", "5", "--scroll-at", "400", "600",
        "--wait", "0", "--expect-template", "real/sign_in/btn_sign", "--out", str(out),
    ]) == 1
    live.controller.move_to.assert_not_called()
    live.controller.send.assert_not_called()
    assert "控制守卫拒绝输入" in _report(out)[0]["error"]


@pytest.mark.parametrize("failure", ["foreground", "guard", "hotkey", "moved", "cancel", "send", "geometry"])
def test_verify_live_failure_prevents_or_does_not_retry_input(sample, live, tmp_path, failure):
    if failure == "foreground":
        live.foreground.return_value = False
    elif failure == "guard":
        live.guard.can_act.return_value = (False, "human active")
    elif failure == "hotkey":
        live.hotkey.start.return_value = False
    elif failure == "moved":
        def move():
            live.capture.window.client = (50, 50, 1970, 1130)
            return True
        live.capture.refresh_window.side_effect = move
    elif failure == "cancel":
        def make_hotkey(**kwargs):
            live.hotkey.start.side_effect = lambda: kwargs["on_stop"]() or True
            return live.hotkey
        live.hotkey_type.side_effect = make_hotkey
    elif failure == "send":
        live.controller.send.return_value = SimpleNamespace(ok=False, delivered=False, error="denied")
    elif failure == "geometry":
        live.capture.grab.return_value = cv2.resize(sample.image, (1280, 1024))
    out = tmp_path / "verify"
    assert verify_real_mode.main(["--assets-root", str(sample.root), "--click", "--wait", "0",
                                 "--after-delay", "0", "--out", str(out)]) == 1
    assert live.controller.send.call_count == (1 if failure == "send" else 0)
    assert _report(out)[0]["error"]
    live.capture.close.assert_called_once()


@pytest.mark.parametrize("select", [False, True])
def test_capture_hotkey_saves_once_without_input(sample, live, tmp_path, monkeypatch, select):
    from pynput import keyboard

    listener = Mock()
    def make_listener(on_release):
        listener.start.side_effect = lambda: on_release(keyboard.Key.f8)
        return listener
    monkeypatch.setattr(keyboard, "Listener", make_listener)
    monkeypatch.setattr(capture_templates, "select_region", Mock(return_value=sample.region))
    root = tmp_path / "captured"
    flags = [] if select else ["--rect", "100", "100", "120", "60"]
    assert capture_templates.main(["--screen", "sign_in", "--name", "btn_sign", "--label", "签到",
                                   "--text", "签到", "--root", str(root), "--once", *flags]) == 0
    assert (root / "real/index.yaml").exists()
    live.controller_type.assert_not_called()
    listener.stop.assert_called_once()
    live.capture.close.assert_called_once()


def test_capture_offline_image_saves_without_window_or_hotkey(sample, live, tmp_path, monkeypatch):
    from pynput import keyboard

    listener_type = Mock(side_effect=AssertionError("offline capture must not listen to hotkeys"))
    monkeypatch.setattr(keyboard, "Listener", listener_type)
    root = tmp_path / "captured"
    assert capture_templates.main([
        "--screen", "battle", "--name", "wave_counter", "--label", "战斗波次",
        "--text", "3-5 18%", "--kind", "text", "--image", str(sample.path),
        "--rect", "100", "100", "120", "60", "--root", str(root), "--once",
    ]) == 0
    index = capture_templates.read_yaml(root / "real/index.yaml")
    assert index["templates"][0]["template_id"] == "real/battle/wave_counter"
    assert Path(index["templates"][0]["path"]).exists()
    live.capture_type.assert_not_called()
    live.controller_type.assert_not_called()
    listener_type.assert_not_called()


def test_capture_offline_image_requires_rect(sample, live, tmp_path):
    with pytest.raises(SystemExit) as exc:
        capture_templates.main([
            "--screen", "battle", "--name", "wave_counter", "--label", "战斗波次",
            "--image", str(sample.path), "--root", str(tmp_path / "captured"),
        ])
    assert exc.value.code == 2
    live.capture_type.assert_not_called()


def test_capture_cancel_does_not_save(sample, live, tmp_path, monkeypatch):
    from pynput import keyboard

    listener = Mock()
    def make_listener(on_release):
        listener.start.side_effect = lambda: on_release(keyboard.Key.f12)
        return listener
    monkeypatch.setattr(keyboard, "Listener", make_listener)
    root = tmp_path / "captured"
    assert capture_templates.main(["--screen", "sign_in", "--name", "btn_sign", "--label", "签到",
                                   "--root", str(root), "--once"]) == 0
    assert not root.exists()
    live.capture.grab.assert_not_called()


@pytest.mark.parametrize("mode", ["confirm", "f12", "event", "escape", "closed"])
def test_region_selection_confirmation_and_cancellation(monkeypatch, mode):
    import threading

    stopped = threading.Event()
    callback = Mock()
    monkeypatch.setattr(cv2, "namedWindow", Mock())
    monkeypatch.setattr(cv2, "resizeWindow", Mock())
    monkeypatch.setattr(cv2, "setMouseCallback", callback)
    monkeypatch.setattr(cv2, "imshow", Mock())
    monkeypatch.setattr(cv2, "getWindowProperty", Mock(return_value=0 if mode == "closed" else 1))
    destroy = Mock()
    monkeypatch.setattr(cv2, "destroyWindow", destroy)

    def key(delay):
        assert delay == 50
        mouse = callback.call_args.args[1]
        mouse(cv2.EVENT_LBUTTONDOWN, 20, 30, 0, None)
        mouse(cv2.EVENT_LBUTTONUP, 100, 90, 0, None)
        if mode == "event":
            stopped.set()
        return {"confirm": 13, "f12": 0x7B0000, "escape": 27}.get(mode, -1)

    monkeypatch.setattr(cv2, "waitKeyEx", key)
    result = capture_templates.select_region(np.zeros((1080, 1920, 3), np.uint8), stopped)
    assert result == (Rect(20, 30, 80, 60) if mode == "confirm" else None)
    if mode in ("f12", "event"):
        assert stopped.is_set()
    destroy.assert_called_once_with("Capture template")
