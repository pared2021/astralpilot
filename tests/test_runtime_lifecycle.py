import threading
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
import pytest

from astralpilot.action.base import Controller, RecordingController
from astralpilot.action.mock import MockController
from astralpilot.action.win32ctl import (
    MOUSEEVENTF_LEFTDOWN,
    MOUSEEVENTF_LEFTUP,
    BackgroundController,
    Win32Controller,
)
from astralpilot.capture.base import CaptureSource
from astralpilot.capture.window import WindowCapture
from astralpilot.core.config import Config
from astralpilot.core.exceptions import SafetyAbortError, TaskTimeoutError
from astralpilot.core.logger import Ev, EventBus
from astralpilot.core.types import Action, ActionKind, Decision, Frame, OcrHit, Perception, Rect, ScreenEstimate, TaskStatus
from astralpilot.memory.experience import ExperienceStore
from astralpilot.runtime.bootstrap import build_stack
from astralpilot.runtime.engine import Engine
from astralpilot.tasks.base import SubGoal, TaskContext
from astralpilot.tasks.daily import DailyTask


class PassthroughController(Controller):
    def open(self) -> None:
        pass

    def _execute(self, action: Action) -> None:
        pass


@pytest.fixture
def authorized_real_input(tmp_path):
    """真实后端测试必须显式授权：授权门禁默认拒绝一切真实输入。"""
    from astralpilot.action import authorization as auth

    gate = auth.AuthorizationGate(tmp_path / "authorization_audit.jsonl")
    auth.set_gate(gate)
    now = datetime.now(timezone.utc)
    gate.grant(
        task="daily",
        window_title="测试窗口",
        window_hwnd=12345,
        not_before=now - timedelta(minutes=1),
        not_after=now + timedelta(minutes=10),
        allowed_intents={"navigate"},
        stop_conditions=("emergency_stop", "测试结束"),
        granted_by="pytest",
        reason="真实后端回归测试显式授权",
    )
    yield gate
    auth.set_gate(None)


@pytest.fixture
def stack_parts(monkeypatch):
    capture = Mock(spec=CaptureSource)
    capture.hwnd = None
    capture.is_open = False
    events = []

    def open_capture():
        capture.hwnd = 123
        capture.is_open = True
        events.append("capture.open")

    capture.open.side_effect = open_capture
    controller = Mock()
    guard = Mock()
    guard.bind_target.side_effect = lambda hwnd: events.append(("guard.bind", hwnd))
    guard.start.side_effect = lambda: events.append("guard.start") or True
    build_engine = Mock()
    monkeypatch.setattr("astralpilot.runtime.bootstrap.Config.load", lambda path: Config())
    monkeypatch.setattr("astralpilot.capture.build_capture", Mock(return_value=capture))
    monkeypatch.setattr("astralpilot.action.build_controller", Mock(return_value=controller))
    monkeypatch.setattr("astralpilot.action.guard.HumanPresenceGuard", Mock(return_value=guard))
    monkeypatch.setattr("astralpilot.runtime.bootstrap.build_engine", build_engine)
    return capture, guard, build_engine, events


def test_stack_opens_capture_before_guard(stack_parts):
    capture, guard, build_engine, events = stack_parts
    stack = build_stack()
    assert events == ["capture.open", ("guard.bind", 123), "guard.start"]
    assert stack["guard"] is guard
    assert build_engine.call_args.kwargs["guard"] is guard
    capture.open.assert_called_once()


def test_stack_binds_controller_target_after_capture_open(stack_parts):
    stack = build_stack()

    assert stack["capture"].open.call_count == 1
    assert stack["controller"].target_hwnd == 123


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        ((1920, 1080), (1920, 1080)),
        ((1000, 1000), (1000, 1000)),
        ((1280, 720), (1280, 720)),
    ],
)
def test_controller_maps_logical_corners_with_independent_axis_scales(size, expected):
    width, height = size
    frame = Frame(np.zeros((height, width, 3), np.uint8))
    controller = PassthroughController(humanize=False)
    controller.bind_frame(frame, origin=(10, 20))

    assert controller.to_device(1920, 1080) == (expected[0] + 10, expected[1] + 20)


def test_recording_controller_inherits_independent_axis_scales():
    frame = Frame(np.zeros((1000, 1000, 3), np.uint8))
    inner = PassthroughController(humanize=False)
    controller = RecordingController(inner)
    controller.bind_frame(frame, origin=(5, 7))

    assert controller.to_device(1920, 1080) == (1005, 1007)


def test_background_controller_uses_height_scale_for_y(monkeypatch, authorized_real_input):
    frame = Frame(np.zeros((1000, 1000, 3), np.uint8))
    controller = BackgroundController(123, humanize=False)
    controller.bind_frame(frame)
    controller._post = Mock()
    monkeypatch.setattr(controller, "_current_window_title", lambda: "测试窗口")
    monkeypatch.setattr(controller, "_current_window_hwnd", lambda: 12345)
    controller.task_id = "daily"

    action = Action.click(1920, 1080)
    action.intent = "navigate"
    result = controller.send(action)
    assert result.ok is True

    lparam = controller._post.call_args_list[0].args[2]
    assert (lparam & 0xFFFF, lparam >> 16) == (1000, 1000)


def test_window_capture_roi_origin_includes_crop_offset():
    capture = WindowCapture(region=(10, 20, 300, 200))
    capture.window = SimpleNamespace(client=(100, 200, 400, 600))

    assert capture.client_origin == (110, 220)


def test_build_controller_passes_foreground_policy(monkeypatch):
    from astralpilot.action import build_controller

    constructor = Mock()
    monkeypatch.setattr("astralpilot.action.win32ctl.Win32Controller", constructor)
    cfg = Config()

    build_controller(cfg)

    assert constructor.call_args.kwargs["require_foreground"] is True


def test_build_controller_can_disable_foreground_policy(monkeypatch):
    from astralpilot.action import build_controller

    constructor = Mock()
    monkeypatch.setattr("astralpilot.action.win32ctl.Win32Controller", constructor)
    cfg = Config()
    cfg.set("safety.require_foreground", False)

    build_controller(cfg)

    assert constructor.call_args.kwargs["require_foreground"] is False


def test_win32_controller_rejects_non_foreground(monkeypatch, authorized_real_input):
    from astralpilot.action import win32ctl

    controller = Win32Controller(humanize=False, require_foreground=True)
    controller.target_hwnd = 123
    api = Mock()
    api.GetForegroundWindow.return_value = 456
    monkeypatch.setattr(win32ctl, "user32", api)
    monkeypatch.setattr(controller, "_current_window_title", lambda: "测试窗口")
    monkeypatch.setattr(controller, "_current_window_hwnd", lambda: 12345)
    controller._send = Mock()
    controller.task_id = "daily"

    action = Action.click(10, 10)
    action.intent = "navigate"
    result = controller.send(action)

    assert result.ok is False
    assert "游戏窗口不在前台" in (result.error or "")
    controller._send.assert_not_called()


def test_stack_does_not_open_synthetic_capture(stack_parts):
    capture, guard, _, events = stack_parts
    stack = build_stack(env=object())
    assert stack["guard"] is None
    assert stack["cfg"].get("capture.backend") == "synthetic"
    assert stack["cfg"].get("action.backend") == "mock"
    assert events == []
    capture.open.assert_not_called()
    guard.start.assert_not_called()


@pytest.mark.parametrize("capture_backend", ["replay", "synthetic"])
@pytest.mark.parametrize("action_backend", ["win32", "directinput", "background"])
def test_offline_capture_rejects_real_input_before_device_creation(
    monkeypatch, capture_backend, action_backend
):
    cfg = Config({
        "capture": {"backend": capture_backend},
        "action": {"backend": action_backend},
    })
    monkeypatch.setattr("astralpilot.runtime.bootstrap.Config.load", lambda path: cfg)
    build_capture = Mock(side_effect=AssertionError("capture must not be created"))
    build_controller = Mock(side_effect=AssertionError("controller must not be created"))
    monkeypatch.setattr("astralpilot.capture.build_capture", build_capture)
    monkeypatch.setattr("astralpilot.action.build_controller", build_controller)

    with pytest.raises(ValueError, match="离线/合成截图源不能与真实输入控制器组合"):
        build_stack()

    build_capture.assert_not_called()
    build_controller.assert_not_called()


def test_mock_input_without_synthetic_environment_is_rejected(monkeypatch):
    cfg = Config({"action": {"backend": "mock"}})
    monkeypatch.setattr("astralpilot.runtime.bootstrap.Config.load", lambda path: cfg)
    build_capture = Mock()
    build_controller = Mock()
    monkeypatch.setattr("astralpilot.capture.build_capture", build_capture)
    monkeypatch.setattr("astralpilot.action.build_controller", build_controller)

    with pytest.raises(ValueError, match="mock 输入控制器必须传入合成环境"):
        build_stack()

    build_capture.assert_not_called()
    build_controller.assert_not_called()


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        ("capture.backend", "unknown", "未知截图后端"),
        ("action.backend", "unknown", "未知输入后端"),
    ],
)
def test_unknown_backend_is_rejected_instead_of_falling_back(monkeypatch, key, value, message):
    cfg = Config()
    cfg.set(key, value)
    monkeypatch.setattr("astralpilot.runtime.bootstrap.Config.load", lambda path: cfg)

    with pytest.raises(ValueError, match=message):
        build_stack()


def test_stack_capture_failure_does_not_start_guard(stack_parts):
    capture, guard, build_engine, _ = stack_parts
    capture.open.side_effect = RuntimeError("capture unavailable")
    with pytest.raises(RuntimeError, match="capture unavailable"):
        build_stack()
    capture.close.assert_called_once()
    guard.start.assert_not_called()
    build_engine.assert_not_called()


def test_stack_build_failure_releases_resources(stack_parts):
    capture, guard, build_engine, _ = stack_parts
    build_engine.side_effect = RuntimeError("build failed")
    with pytest.raises(RuntimeError, match="build failed"):
        build_stack()
    guard.stop.assert_called_once()
    capture.close.assert_called_once()


@pytest.fixture
def engine():
    capture = Mock(spec=CaptureSource)
    capture.hwnd = 123
    capture.is_open = True
    controller = Mock(spec=Win32Controller)
    perception = Mock()
    perception.report.return_value = {}
    estimator = SimpleNamespace(stats={"unknown": 0, "calls": 0})
    planner = Mock()
    planner.report.return_value = {}
    planner.policy.updates = 0
    experience = ExperienceStore(":memory:")
    engine = Engine(Config(), capture, controller, perception, estimator,
                    planner, Mock(), experience, bus=EventBus())
    yield engine
    experience.close()


def test_hotkeys_pause_resume_stop_and_cleanup(engine):
    listener = Mock()

    def create_listener(on_press):
        def trigger():
            on_press(SimpleNamespace(name="f11"))
            assert engine.state.paused
            on_press(SimpleNamespace(name="f11"))
            assert not engine.state.paused
            engine.pause(True)
            on_press(SimpleNamespace(name="f11"))
            assert not engine.state.paused
            on_press(SimpleNamespace(name="f12"))
            assert engine.state.stop_requested

        listener.start.side_effect = trigger
        return listener

    with patch("pynput.keyboard.Listener", side_effect=create_listener):
        progress = engine.run_task(DailyTask(), max_steps=1)
    assert progress.status is TaskStatus.PAUSED
    engine.capture.open.assert_not_called()
    engine.controller.open.assert_not_called()
    engine.controller.send.assert_not_called()
    assert engine.controller.release_all.call_count == 3
    listener.stop.assert_called_once()
    engine.capture.close.assert_called_once()
    engine.controller.close.assert_called_once()


@pytest.mark.parametrize("failure", ["hotkey", "guard"])
def test_control_start_failure_blocks_input(engine, failure):
    engine.guard = Mock()
    engine.guard.start.return_value = failure != "guard"
    with patch("astralpilot.runtime.engine.HotkeyListener") as listener:
        listener.return_value.start.return_value = failure != "hotkey"
        progress = engine.run_task(DailyTask(), max_steps=1)
    assert progress.status is TaskStatus.PAUSED
    engine.controller.open.assert_not_called()
    engine.controller.send.assert_not_called()
    engine.guard.stop.assert_called_once()
    engine.capture.close.assert_called_once()
    if failure == "guard":
        listener.assert_not_called()
    else:
        listener.return_value.stop.assert_called_once()


def test_concurrent_run_task_is_rejected_before_device_use(engine):
    engine._run_lock.acquire()
    try:
        task = DailyTask()
        progress = engine.run_task(task)
    finally:
        engine._run_lock.release()

    assert progress.status is TaskStatus.FAILED
    assert "拒绝并发启动" in progress.message
    assert progress is not task.progress
    assert task.progress.status is TaskStatus.PENDING
    engine.controller.open.assert_not_called()
    engine.controller.send.assert_not_called()


def test_only_one_thread_enters_task_loop(engine):
    engine.capture.hwnd = None
    entered = threading.Event()
    release = threading.Event()
    results = []
    calls = []

    def blocking_subgoal(task, _ctx, _sub, _remaining):
        calls.append(task.id)
        entered.set()
        release.wait(timeout=5)
        engine.state.steps += 1
        return True

    engine._run_subgoal = blocking_subgoal
    first = DailyTask()
    first.id = "first"
    first.subgoals = Mock(return_value=[SubGoal(name="first")])
    second = DailyTask()
    second.id = "second"
    second.subgoals = Mock(return_value=[SubGoal(name="second")])

    thread = threading.Thread(target=lambda: results.append(engine.run_task(first)))
    thread.start()
    try:
        assert entered.wait(timeout=2)
        rejected = engine.run_task(second)
        assert rejected.status is TaskStatus.FAILED
        assert "拒绝并发启动" in rejected.message
        assert second.progress.status is TaskStatus.PENDING
        assert calls == ["first"]
        engine.controller.open.assert_called_once()
    finally:
        release.set()
        thread.join(timeout=5)

    assert not thread.is_alive()
    assert results[0].status is TaskStatus.SUCCESS
    assert calls == ["first"]


def test_rejected_same_task_does_not_mutate_running_progress(engine):
    engine.capture.hwnd = None
    entered = threading.Event()
    release = threading.Event()
    results = []
    task_events = []
    alert_events = []
    engine.bus.subscribe(Ev.TASK, lambda event: task_events.append(dict(event.data)))
    engine.bus.subscribe(Ev.ALERT, lambda event: alert_events.append(dict(event.data)))

    def blocking_subgoal(task, _ctx, _sub, _remaining):
        task.update_progress(37.0, "原任务仍在运行", steps_done=4, steps_total=10)
        entered.set()
        release.wait(timeout=5)
        engine.state.steps += 1
        return True

    engine._run_subgoal = blocking_subgoal
    task = DailyTask()
    task.id = "shared"
    task.subgoals = Mock(return_value=[SubGoal(name="shared")])
    thread = threading.Thread(target=lambda: results.append(engine.run_task(task)))
    thread.start()
    try:
        assert entered.wait(timeout=2)
        running_progress = task.progress
        rejected = engine.run_task(task)

        assert rejected is not running_progress
        assert rejected.status is TaskStatus.FAILED
        assert "拒绝并发启动" in rejected.message
        assert task.progress is running_progress
        assert task.progress.status is TaskStatus.RUNNING
        assert task.progress.percent == 37.0
        assert task.progress.message == "原任务仍在运行"
        assert task.progress.steps_done == 4
        assert not any(event.get("status") == "failed" for event in task_events)
        assert any(
            event.get("rejected") is True and event.get("task_id") == "shared"
            for event in alert_events
        )
    finally:
        release.set()
        thread.join(timeout=5)

    assert not thread.is_alive()
    assert results[0].status is TaskStatus.SUCCESS
    assert task.progress.status is TaskStatus.SUCCESS


@pytest.mark.parametrize(
    "action,humanize",
    [(Action.wait_for(5.0), False), (Action.noop(), True)],
)
def test_controller_delay_is_interrupted_by_stop(action, humanize, monkeypatch):
    controller = PassthroughController(humanize=humanize)
    entered = threading.Event()
    original_sleep = time.sleep

    def observed_sleep(seconds):
        entered.set()
        return original_sleep(seconds)

    monkeypatch.setattr("astralpilot.action.base.time.sleep", observed_sleep)
    if hasattr(controller, "_wait"):
        original_wait = controller._wait

        def observed_wait(seconds):
            entered.set()
            return original_wait(seconds)

        controller._wait = observed_wait
    monkeypatch.setattr("astralpilot.action.base.random.uniform", lambda *_: 5.0)
    results = []
    thread = threading.Thread(target=lambda: results.append(controller.send(action)))
    thread.start()
    try:
        assert entered.wait(timeout=2)
        started = time.perf_counter()
        controller.request_stop()
        thread.join(timeout=1)
        elapsed = time.perf_counter() - started
    finally:
        if hasattr(controller, "reset_stop"):
            controller.reset_stop()
        thread.join(timeout=1)

    assert not thread.is_alive()
    assert elapsed < 0.5
    assert results[0].ok is False
    assert "ControllerCancelledError" in results[0].error
    controller.humanize = False
    assert controller.send(Action.noop()).ok is True


def test_hold_move_stop_releases_keys_without_real_input(monkeypatch, authorized_real_input):
    controller = Win32Controller(humanize=False)
    entered = threading.Event()
    key_events = []

    def record_key(key, up=False):
        key_events.append((key, up))
        if not up:
            entered.set()

    monkeypatch.setattr(controller, "_key_event", record_key)
    monkeypatch.setattr(controller, "_send", Mock())
    monkeypatch.setattr(controller, "_current_window_title", lambda: "测试窗口")
    monkeypatch.setattr(controller, "_current_window_hwnd", lambda: 12345)
    controller.task_id = "daily"
    results = []
    action = Action.hold_move(["w"], 5.0)
    action.intent = "navigate"
    thread = threading.Thread(
        target=lambda: results.append(controller.send(action))
    )
    thread.start()
    try:
        assert entered.wait(timeout=2)
        started = time.perf_counter()
        controller.request_stop()
        thread.join(timeout=1)
        elapsed = time.perf_counter() - started
    finally:
        thread.join(timeout=1)

    assert not thread.is_alive()
    assert elapsed < 0.5
    assert results[0].ok is False
    assert "ControllerCancelledError" in results[0].error
    assert ("w", False) in key_events
    assert ("w", True) in key_events
    assert not controller._held


def test_drag_stop_releases_mouse_without_real_input(monkeypatch, authorized_real_input):
    controller = Win32Controller(humanize=False)
    entered = threading.Event()
    inputs = []

    def record_input(*items):
        inputs.extend(items)
        if any(item.union.mi.dwFlags == MOUSEEVENTF_LEFTDOWN for item in items):
            entered.set()

    monkeypatch.setattr(controller, "_send", record_input)
    monkeypatch.setattr(controller, "_abs_coords", lambda x, y: (x, y))
    monkeypatch.setattr(controller, "_current_window_title", lambda: "测试窗口")
    monkeypatch.setattr(controller, "_current_window_hwnd", lambda: 12345)
    controller.task_id = "daily"
    results = []
    action = Action.drag(10, 20, 110, 220, 5.0)
    action.intent = "navigate"
    thread = threading.Thread(
        target=lambda: results.append(controller.send(action))
    )
    thread.start()
    try:
        assert entered.wait(timeout=2)
        started = time.perf_counter()
        controller.request_stop()
        thread.join(timeout=1)
        elapsed = time.perf_counter() - started
    finally:
        thread.join(timeout=1)

    flags = [item.union.mi.dwFlags for item in inputs]
    assert not thread.is_alive()
    assert elapsed < 0.5
    assert results[0].ok is False
    assert "ControllerCancelledError" in results[0].error
    assert MOUSEEVENTF_LEFTDOWN in flags
    assert MOUSEEVENTF_LEFTUP in flags
    assert flags[-1] == MOUSEEVENTF_LEFTUP
    assert not controller._mouse_held


def test_engine_stop_requests_controller_cancellation_before_release(engine):
    engine.request_stop()

    engine.controller.request_stop.assert_called_once_with()
    engine.controller.release_all.assert_called_once_with()
    assert engine.state.stop_requested is True


def test_task_start_resets_controller_cancellation(engine):
    task = DailyTask()
    task.subgoals = Mock(return_value=[])

    assert engine.run_task(task).status is TaskStatus.SUCCESS

    engine.controller.reset_stop.assert_called_once_with()


def test_human_presence_cancels_and_releases_controller(engine):
    engine._on_human_presence()

    assert engine.state.human_takeover is True
    engine.controller.request_stop.assert_called_once_with()
    engine.controller.release_all.assert_called_once_with()


def test_guard_yield_interrupts_and_allowed_state_resets_cancel(engine):
    frame = Frame(np.zeros((8, 8, 3), np.uint8))
    engine.producer = Mock()
    engine.producer.next.return_value = frame
    engine.perception.frame_changed.return_value = (True, 0.0)
    engine.perception.perceive.return_value = Perception(frame)
    engine.estimator = Mock()
    engine.estimator.estimate.return_value = ScreenEstimate("mail", 1.0)
    engine.graph.get.return_value = None
    engine.graph.neighbors.return_value = []
    engine.guard = Mock()
    engine.guard.can_act.side_effect = [(False, "human active"), (True, "")]
    engine.planner.decide.return_value = Decision(Action.click(10, 10), "mail", 1.0)
    engine.controller.send.side_effect = RuntimeError("stop after send")

    with pytest.raises(RuntimeError, match="stop after send"):
        engine.step(None, TaskContext(), None)
    engine.controller.request_stop.assert_called_once_with()
    engine.controller.reset_stop.assert_not_called()

    with pytest.raises(RuntimeError, match="stop after send"):
        engine.step(None, TaskContext(), None)
    engine.controller.reset_stop.assert_called_once_with()
    assert engine.state.human_takeover is False


def test_task_event_includes_truth_progress_snapshot(engine):
    engine.capture.truth = Mock(return_value={"progress": {"chests_opened": 10}})
    task = DailyTask()
    task.subgoals = Mock(return_value=[])
    events = []
    engine.bus.subscribe(Ev.TASK, lambda event: events.append(dict(event.data)))

    engine.run_task(task)

    terminal = next(event for event in events if event["status"] == "success")
    assert terminal["truth_progress"] == {"chests_opened": 10}


def test_task_restarts_guard_and_listener_and_preserves_stop_hook(engine):
    engine.guard = Mock()
    engine.guard.start.return_value = True
    stop_hook = Mock(return_value=False)
    engine.set_stop_hook(stop_hook)
    task = DailyTask()
    task.subgoals = Mock(return_value=[])
    engine.capture.is_open = False
    with patch("astralpilot.runtime.engine.HotkeyListener") as listener:
        listener.return_value.start.return_value = True
        for _ in range(2):
            assert engine.run_task(task).status is TaskStatus.SUCCESS
        assert listener.call_count == 2
        assert listener.return_value.stop.call_count == 2
    assert engine.guard.bind_target.call_count == 2
    engine.guard.bind_target.assert_called_with(123)
    assert engine.guard.start.call_count == 2
    assert engine.guard.stop.call_count == 2
    assert engine.capture.open.call_count == 2
    assert engine._stop_hook is stop_hook
    assert stop_hook.call_count == 2


def test_synthetic_task_does_not_register_hotkeys(engine):
    engine.capture.hwnd = None
    task = DailyTask()
    task.subgoals = Mock(return_value=[])
    with patch("astralpilot.runtime.engine.HotkeyListener") as listener:
        assert engine.run_task(task).status is TaskStatus.SUCCESS
        listener.assert_not_called()


def test_task_step_budget_is_shared_across_subgoals(engine):
    engine.capture.hwnd = None
    task = DailyTask()
    task.subgoals = Mock(return_value=[
        SubGoal(name="first"), SubGoal(name="second"), SubGoal(name="third"),
    ])

    def finish_subgoal(_task, _ctx, _sub, remaining):
        engine.state.steps += min(3, remaining)
        return True

    engine._run_subgoal = Mock(side_effect=finish_subgoal)
    progress = engine.run_task(task, max_steps=5)

    assert [call.args[3] for call in engine._run_subgoal.call_args_list] == [5, 2]
    assert engine.state.steps == 5
    assert progress.status is TaskStatus.FAILED
    assert progress.message == "达到任务步数上限：5"


def test_task_can_succeed_on_final_budgeted_step(engine):
    engine.capture.hwnd = None
    task = DailyTask()
    task.subgoals = Mock(return_value=[SubGoal(name="last")])
    task.is_complete = Mock(return_value=True)

    def finish_subgoal(_task, _ctx, _sub, remaining):
        engine.state.steps += remaining
        return True

    engine._run_subgoal = Mock(side_effect=finish_subgoal)
    progress = engine.run_task(task, max_steps=5)

    assert engine.state.steps == 5
    assert progress.status is TaskStatus.SUCCESS
    task.is_complete.assert_called_once()


def test_stop_during_planning_prevents_sending_action(engine):
    frame = Frame(np.zeros((8, 8, 3), np.uint8))
    perc = Perception(frame)
    engine.producer = Mock()
    engine.producer.next.return_value = frame
    engine.perception.frame_changed.return_value = (True, 0.0)
    engine.perception.perceive.return_value = perc
    engine.estimator = Mock()
    engine.estimator.estimate.return_value = ScreenEstimate("mail", 1.0)
    engine.graph.get.return_value = None

    def decide(*args):
        engine.request_stop()
        return Decision(Action.click(10, 10), "mail", 1.0)

    engine.planner.decide.side_effect = decide
    with pytest.raises(SafetyAbortError):
        engine.step(None, TaskContext(), None)
    engine.controller.send.assert_not_called()


def _set_unknown_frame(engine):
    frame = Frame(np.zeros((8, 8, 3), np.uint8))
    engine.producer = Mock()
    engine.producer.next.return_value = frame
    engine.perception.frame_changed.return_value = (True, 0.0)
    engine.perception.perceive.return_value = Perception(frame)
    engine.estimator = Mock()
    engine.estimator.estimate.return_value = ScreenEstimate("unknown", 0.0, known=False)
    engine.graph.get.return_value = None
    engine.planner.decide.return_value = Decision(Action.click(960, 600), "unknown", 0.0)


def test_controller_feedback_updates_task_progress(engine):
    frame = Frame(np.zeros((8, 8, 3), np.uint8))
    engine.producer = Mock()
    engine.producer.next.return_value = frame
    engine.perception.frame_changed.return_value = (True, 0.0)
    engine.perception.perceive.return_value = Perception(frame)
    engine.estimator = Mock()
    engine.estimator.estimate.return_value = ScreenEstimate("mail", 1.0)
    engine.graph.get.return_value = None
    engine.planner.decide.return_value = Decision(Action.wait_for(0.0), "mail", 1.0)
    engine.controller.take_feedback = Mock(return_value={
        "progress": {"main_story_chapter": 2},
    })
    ctx = TaskContext(progress={"main_story_chapter": 1})

    engine.step(None, ctx, None)

    assert ctx.progress["main_story_chapter"] == 2


def test_unknown_blocks_real_controller_input_and_learning(engine):
    _set_unknown_frame(engine)

    record = engine.step(None, TaskContext(), None)

    engine.planner.decide.assert_not_called()
    engine.planner.learn.assert_not_called()
    sent = engine.controller.send.call_args.args[0]
    assert sent.kind is ActionKind.WAIT
    assert record.decision_source == "unknown_blocked"
    assert "真实输入已阻断" in record.reason


def test_unknown_recovery_remains_available_to_synthetic_controller(engine):
    _set_unknown_frame(engine)
    engine.controller.allows_unknown_recovery = True

    engine.step(None, TaskContext(), None)

    engine.planner.decide.assert_called_once()
    sent = engine.controller.send.call_args.args[0]
    assert sent.kind is ActionKind.CLICK


def test_unknown_recovery_policy_is_explicit_per_controller():
    assert Win32Controller(humanize=False).allows_unknown_recovery is False
    assert MockController(object()).allows_unknown_recovery is True


@pytest.mark.parametrize("allowed", [True, False])
def test_recording_controller_inherits_unknown_recovery_policy(allowed):
    inner = Mock()
    inner.allows_unknown_recovery = allowed
    assert RecordingController(inner).allows_unknown_recovery is allowed


def test_task_timeout_raises_before_input(engine):
    engine.ecfg.task_timeout = 1.0
    engine.state.started_at = 1.0

    with pytest.raises(TaskTimeoutError, match="任务运行 .* 秒超过上限"):
        engine._check_safety()


def test_task_timeout_fails_without_retry_or_input(engine):
    engine.ecfg.task_timeout = 1.0
    engine.capture.hwnd = None
    task = DailyTask()

    def subgoals(_ctx):
        engine.state.started_at = 1.0
        return [SubGoal(name="timeout")]

    task.subgoals = subgoals
    progress = engine.run_task(task)

    assert progress.status is TaskStatus.FAILED
    assert "任务运行" in progress.message
    assert engine.state.steps == 0
    assert engine.state.errors == 1
    assert engine.state.started_at == 0.0
    engine.controller.send.assert_not_called()


def test_runtime_exception_stops_listener_and_guard(engine):
    engine.guard = Mock()
    engine.guard.start.return_value = True
    task = DailyTask()
    task.subgoals = Mock(side_effect=RuntimeError("task failed"))
    with patch("astralpilot.runtime.engine.HotkeyListener") as listener:
        listener.return_value.start.return_value = True
        assert engine.run_task(task).status is TaskStatus.FAILED
        listener.return_value.stop.assert_called_once()
    engine.guard.stop.assert_called_once()
    engine.controller.close.assert_called_once()
    engine.capture.close.assert_called_once()


@pytest.mark.parametrize("stage", ["perception", "planning"])
@pytest.mark.parametrize("immediate_resume", [False, True])
def test_pause_discards_stale_frame_and_decision(engine, stage, immediate_resume):
    frames = [Frame(np.zeros((8, 8, 3), np.uint8), seq=i) for i in (1, 2)]
    engine.producer = Mock()
    engine.producer.next.side_effect = frames
    engine.perception.frame_changed.return_value = (True, 0.0)
    engine.estimator = Mock()
    engine.estimator.estimate.return_value = ScreenEstimate("mail", 1.0)
    engine.graph.get.return_value = None
    engine.graph.neighbors.return_value = []
    engine.guard = Mock()
    engine.guard.can_act.return_value = (True, "")

    def perceive(frame, **kwargs):
        if stage == "perception" and frame.seq == 1:
            engine.pause(True)
            if immediate_resume:
                engine.pause(False)
        return Perception(frame)

    def decide(perc, *args):
        if stage == "planning" and perc.frame.seq == 1:
            engine.pause(True)
            if immediate_resume:
                engine.pause(False)
        return Decision(Action.click(perc.frame.seq, 10), "mail", 1.0)

    def resume():
        if engine.state.paused:
            engine.controller.send.assert_not_called()
            engine.pause(False)

    engine.perception.perceive.side_effect = perceive
    engine.planner.decide.side_effect = decide
    engine._wait_if_paused = Mock(side_effect=resume)
    engine.controller.send.side_effect = RuntimeError("stop after send")
    with pytest.raises(RuntimeError, match="stop after send"):
        engine.step(None, TaskContext(), None)
    assert engine.producer.next.call_count == 2
    engine.controller.send.assert_called_once()
    assert engine.controller.send.call_args.args[0].x == 2
    assert engine.guard.can_act.call_count == (2 if stage == "planning" else 1)


def test_result_ocr_is_only_visible_to_task(engine):
    frame = Frame(np.zeros((8, 8, 3), np.uint8))
    perc = Perception(frame)
    engine.producer = Mock()
    engine.producer.next.return_value = frame
    engine.perception.frame_changed.return_value = (True, 0.0)
    engine.perception.perceive.return_value = perc
    engine.perception.cfg.enable_ocr = True
    engine.perception.ocr.cfg.enabled = True
    engine.perception.ocr.recognize.return_value = [OcrHit("已领取", Rect(100, 100, 120, 25))]
    engine.perception.stats = {"ocr_ms": 0, "total_ms": 0, "ocr_runs": 0, "ocr_full_runs": 0}
    engine.estimator = Mock()
    engine.estimator.estimate.return_value = ScreenEstimate("mail", 1.0)
    engine.graph.get.return_value = None
    engine.planner.decide.return_value = Decision(Action.press("esc"), "mail", 1.0)
    engine.controller.send.side_effect = RuntimeError("stop after send")
    task = DailyTask()
    ctx = TaskContext(task_id="daily", task=task)
    sub = SubGoal(name="领取邮件", needs_ocr=True)
    with pytest.raises(RuntimeError, match="stop after send"):
        engine.step(task, ctx, sub)
    assert ctx.progress["mail_claimed"]
    assert perc.texts == []
    assert ctx.perception.texts[0].text == "已领取"
    assert engine.estimator.estimate.call_args.args[0] is perc
    assert engine.planner.decide.call_args.args[0] is perc
    engine.perception.ocr.recognize.assert_called_once_with(frame, force=True)


@pytest.mark.parametrize("real,expected", [(True, 1), (False, 8)])
def test_e2e_real_stop_cancels_remaining_jobs(monkeypatch, tmp_path, real, expected):
    from scripts import run_e2e

    args = ["run_e2e.py", "--task", "all", "--repeat", "2", "--out", str(tmp_path)]
    if real:
        args.append("--real")
    monkeypatch.setattr("sys.argv", args)
    monkeypatch.setattr(run_e2e.time, "sleep", Mock())
    monkeypatch.setattr(run_e2e, "print_report", Mock())

    def stopped(job):
        return {
            "task": job["task_id"], "seed": job["seed"], "status": "paused", "success": False,
            "steps": 1, "ms_per_step": 0, "recognition": {"screen_accuracy": 0},
            "goal": {"met": 0, "ratio": 0, "detail": {}},
        }

    run_job = Mock(side_effect=stopped)
    monkeypatch.setattr(run_e2e, "_run_job", run_job)
    assert run_e2e.main() == 1
    assert run_job.call_count == expected
