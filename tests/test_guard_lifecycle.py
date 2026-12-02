"""用 mock WinAPI、内存消息队列和受控线程工厂验证生命周期，绝不注册真实钩子。

线程工厂为 Mock，委托 Python 测试线程执行以保留真实并发次序；所有 Win32
线程 ID、队列、句柄、消息、前台窗口均为替身，不读取/发送任何系统输入。
"""

from __future__ import annotations

import ctypes
import queue
import threading
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from astralpilot.action import guard
from astralpilot.core.config import Config
from astralpilot.core.exceptions import SafetyAbortError
from astralpilot.runtime.bootstrap import build_guard


WIDE = (1 << 40) + 123 if ctypes.sizeof(ctypes.c_void_p) == 8 else 0x12345678


class FakeWinAPI:
    def __init__(self):
        self.calls = []
        self.queues = {}
        self.thread_ids = {}
        self.pumping = threading.Event()
        self.dispatched = threading.Event()
        self.gates = []
        self.user32 = Mock()
        self.kernel32 = Mock()
        self.user32.PeekMessageW.side_effect = self.peek
        self.user32.SetWindowsHookExW.side_effect = self.install
        self.user32.GetMessageW.side_effect = self.get_message
        self.user32.TranslateMessage.side_effect = lambda *args: self.record("translate", *args) or 1
        self.user32.DispatchMessageW.side_effect = self.dispatch
        self.user32.UnhookWindowsHookEx.side_effect = lambda h: self.record("unhook", h) or 1
        self.user32.PostThreadMessageW.side_effect = self.post
        self.user32.CallNextHookEx.return_value = WIDE
        self.user32.GetForegroundWindow.return_value = WIDE
        self.kernel32.GetCurrentThreadId.side_effect = lambda: self.thread_ids[threading.get_ident()]
        self.kernel32.GetModuleHandleW.return_value = WIDE

    def record(self, operation, *args):
        self.calls.append((operation, threading.get_ident(), args))

    def peek(self, *args):
        self.record("queue", *args)
        native_id = 0x60000000 + len(self.queues)
        self.thread_ids[threading.get_ident()] = native_id
        self.queues[native_id] = queue.Queue()
        return 0  # 无消息不是队列创建失败。

    def install(self, *args):
        self.record("install", *args)
        return WIDE + args[0]

    def get_message(self, *args):
        self.record("pump", *args)
        self.pumping.set()
        native_id = self.thread_ids[threading.get_ident()]
        message = self.queues[native_id].get(timeout=5)
        if isinstance(message, Exception):
            raise message
        if callable(message):
            return message()
        return message

    def dispatch(self, *args):
        self.record("dispatch", *args)
        self.dispatched.set()
        return 0

    def post(self, native_id, message, w_param, l_param):
        self.record("post", native_id, message, w_param, l_param)
        assert message == guard.WM_QUIT
        assert native_id in self.queues
        self.queues[native_id].put(0)
        return 1

    def gate(self):
        gate = threading.Event()
        self.gates.append(gate)
        return gate


@pytest.fixture
def lifecycle(monkeypatch):
    api = FakeWinAPI()
    factory = Mock(wraps=threading.Thread)
    monkeypatch.setattr(guard, "user32", api.user32)
    monkeypatch.setattr(guard, "kernel32", api.kernel32)
    # 只替换 guard 的线程命名空间，不修改全局 threading 模块。
    monkeypatch.setattr(guard, "threading", SimpleNamespace(
        Thread=factory, Event=threading.Event, RLock=threading.RLock,
        current_thread=threading.current_thread,
    ))
    guards = []

    def make_guard():
        g = guard.HumanPresenceGuard()
        g.bind_target(WIDE)
        guards.append(g)
        return g

    yield api, factory, make_guard
    for gate in api.gates:
        gate.set()
    api.user32.PostThreadMessageW.side_effect = api.post
    for g in guards:
        g.stop()
        if g._thread is not None:
            g._thread.join(timeout=5)
            assert not g._thread.is_alive(), "测试 worker 必须退出"
            g.stop()


def test_start_waits_for_both_hooks_and_pumps_on_installing_thread(lifecycle):
    api, factory, make_guard = lifecycle
    g = make_guard()
    entered, release, returned = api.gate(), api.gate(), threading.Event()
    results = []

    def install(*args):
        if args[0] == guard.WH_KEYBOARD_LL:
            entered.set()
            assert release.wait(5)
        return api.install(*args)

    def start():
        results.append(g.start())
        returned.set()

    api.user32.SetWindowsHookExW.side_effect = install
    caller = threading.Thread(target=start, daemon=True)
    caller.start()
    assert entered.wait(5)
    assert not returned.is_set(), "第二个钩子尚未安装，start 不得提前成功"
    assert not g.can_act()[0]
    release.set()
    caller.join(5)
    assert results == [True]
    assert api.pumping.wait(5)
    assert g.can_act() == (True, "")
    worker = g._thread
    assert g.start() is True  # 模拟 build_guard 后 engine 再次 start。
    assert g._thread is worker
    assert factory.call_count == 1
    assert api.user32.SetWindowsHookExW.call_count == 2
    api.queues[g._native_thread_id].put(1)
    assert api.dispatched.wait(5)
    g.stop()
    operations = [entry[0] for entry in api.calls]
    assert operations[:4] == ["queue", "install", "install", "pump"]
    assert "translate" in operations and "dispatch" in operations
    worker_calls = [entry for entry in api.calls if entry[0] != "post"]
    assert {entry[1] for entry in worker_calls} == {worker.ident}
    assert worker.ident != threading.get_ident()
    assert api.user32.UnhookWindowsHookEx.call_args_list == [
        call(WIDE + guard.WH_KEYBOARD_LL), call(WIDE + guard.WH_MOUSE_LL),
    ]


def test_concurrent_start_waits_on_same_worker(lifecycle, monkeypatch):
    api, factory, make_guard = lifecycle
    g = make_guard()
    entered, release = api.gate(), api.gate()
    second_waiting = threading.Event()
    results = []

    def install(*args):
        entered.set()
        assert release.wait(5)
        return api.install(*args)

    api.user32.SetWindowsHookExW.side_effect = install
    first = threading.Thread(target=lambda: results.append(g.start()), daemon=True)
    first.start()
    assert entered.wait(5)
    real_wait = g._ready.wait

    def wait(timeout):
        if threading.current_thread().name == "second-start":
            second_waiting.set()
        return real_wait(timeout)

    monkeypatch.setattr(g._ready, "wait", wait)
    second = threading.Thread(target=lambda: results.append(g.start()), name="second-start", daemon=True)
    second.start()
    assert second_waiting.wait(5)
    assert results == []
    assert factory.call_count == 1
    release.set()
    first.join(5)
    second.join(5)
    assert results == [True, True]
    assert api.user32.SetWindowsHookExW.call_count == 2


def test_failed_start_waits_for_partial_unhook(lifecycle):
    api, _, make_guard = lifecycle
    g = make_guard()
    entered, release = api.gate(), api.gate()
    results = []
    api.user32.SetWindowsHookExW.side_effect = [WIDE, 0]

    def unhook(handle):
        entered.set()
        assert release.wait(5)
        api.record("unhook", handle)
        return 1

    api.user32.UnhookWindowsHookEx.side_effect = unhook
    caller = threading.Thread(target=lambda: results.append(g.start()), daemon=True)
    caller.start()
    assert entered.wait(5)
    assert results == []
    assert not g._ready.is_set()
    assert not g.can_act()[0]
    release.set()
    caller.join(5)
    assert results == [False]
    assert g._thread is None
    assert api.user32.UnhookWindowsHookEx.call_count == 1


@pytest.mark.parametrize("results,expected", [([0], []), ([WIDE, 0], [WIDE])])
def test_partial_install_failure_cleans_up_before_start_returns(lifecycle, results, expected):
    api, _, make_guard = lifecycle
    g = make_guard()
    api.user32.SetWindowsHookExW.side_effect = results
    assert g.start() is False
    assert [c.args[0] for c in api.user32.UnhookWindowsHookEx.call_args_list] == expected
    api.user32.GetMessageW.assert_not_called()
    assert g._thread is None
    assert g._hooks == []
    assert g._cb_mouse is g._cb_kb is None
    assert not g.can_act()[0]
    g.stop()
    g.stop()
    assert not g.can_act()[0]
    api.user32.SetWindowsHookExW.side_effect = api.install
    assert g.start() is True


@pytest.mark.parametrize("stage", ["queue", "module", "module_null", "first_hook", "second_hook", "callback"])
def test_startup_exceptions_wake_start_and_fail_closed(lifecycle, monkeypatch, stage):
    api, _, make_guard = lifecycle
    g = make_guard()
    error = OSError("mock startup failure")
    if stage == "queue":
        api.user32.PeekMessageW.side_effect = error
    elif stage == "module":
        api.kernel32.GetModuleHandleW.side_effect = error
    elif stage == "module_null":
        api.kernel32.GetModuleHandleW.return_value = None
    elif stage == "callback":
        monkeypatch.setattr(g, "_make_proc", Mock(side_effect=error))
    else:
        api.user32.SetWindowsHookExW.side_effect = [error] if stage == "first_hook" else [WIDE, error]
    assert g.start() is False
    assert g._ready.is_set()
    assert g._thread is None
    assert not g.can_act()[0]
    assert api.user32.UnhookWindowsHookEx.call_count == (1 if stage == "second_hook" else 0)


def test_thread_start_exception_returns_false(lifecycle):
    _, factory, make_guard = lifecycle
    g = make_guard()
    worker = Mock()
    worker.start.side_effect = RuntimeError("cannot start thread")
    worker.is_alive.return_value = False
    factory.side_effect = None
    factory.return_value = worker
    assert g.start() is False
    assert g._ready.is_set()
    assert g._thread is None
    assert not g.can_act()[0]
    g.stop()
    worker.join.assert_not_called()


def test_native_stop_is_idempotent_and_restart_uses_new_queue(lifecycle):
    api, factory, make_guard = lifecycle
    g = make_guard()
    ids = []
    for _ in range(2):
        assert g.start()
        worker, native_id = g._thread, g._native_thread_id
        assert native_id != worker.ident  # 防止把 Python ident 当 Win32 native ID。
        ids.append(native_id)
        g.stop()
        g.stop()
        assert not worker.is_alive()
        assert g._thread is None
        assert g._cb_mouse is g._cb_kb is None
        assert not g.can_act()[0]
    assert ids[0] != ids[1]
    assert factory.call_count == 2
    assert api.user32.PostThreadMessageW.call_args_list == [call(i, guard.WM_QUIT, 0, 0) for i in ids]
    assert api.user32.UnhookWindowsHookEx.call_count == 4


@pytest.mark.parametrize("message", [-1, 0, OSError("mock pump failure")])
def test_worker_failure_or_unexpected_quit_revokes_permission(lifecycle, message):
    api, _, make_guard = lifecycle
    g = make_guard()
    assert g.start()
    worker = g._thread
    api.queues[g._native_thread_id].put(message)
    worker.join(5)
    assert not worker.is_alive()
    assert not g.can_act()[0]
    assert g.stats.last_reason == "guard unavailable"
    assert api.user32.UnhookWindowsHookEx.call_count == 2
    assert g.start() is True  # 不需要先 stop 才能回收已经退出的 worker。
    assert g._thread is not worker


def test_dispatch_exception_revokes_permission(lifecycle):
    api, _, make_guard = lifecycle
    g = make_guard()
    api.user32.DispatchMessageW.side_effect = RuntimeError("mock dispatch failure")
    assert g.start()
    worker = g._thread
    api.queues[g._native_thread_id].put(1)
    worker.join(5)
    assert not worker.is_alive()
    assert not g.can_act()[0]
    assert api.user32.UnhookWindowsHookEx.call_count == 2


@pytest.mark.parametrize("post_result", [False, OSError("mock post failure")])
def test_stop_timeout_preserves_live_worker_and_callback_references(lifecycle, monkeypatch, post_result):
    api, factory, make_guard = lifecycle
    g = make_guard()
    assert g.start()
    assert api.pumping.wait(5)
    worker, mouse, keyboard = g._thread, g._cb_mouse, g._cb_kb
    real_join = worker.join
    join = Mock()  # 模拟 join 超时，不让单元测试实际等待两秒。
    monkeypatch.setattr(worker, "join", join)
    api.user32.PostThreadMessageW.side_effect = post_result if isinstance(post_result, Exception) else None
    api.user32.PostThreadMessageW.return_value = post_result
    g.stop()
    join.assert_called_once_with(timeout=g._STOP_TIMEOUT)
    assert worker.is_alive()
    assert g._thread is worker
    assert g._cb_mouse is mouse and g._cb_kb is keyboard
    assert len(g._hooks) == 2
    assert not g.can_act()[0]
    assert not g.start(), "旧 worker 未退出时不能启动新 worker"
    assert factory.call_count == 1
    api.user32.PostThreadMessageW.side_effect = api.post
    monkeypatch.setattr(worker, "join", real_join)
    g.stop()
    assert g._thread is None


@pytest.mark.parametrize("failure", [0, OSError("mock unhook failure")])
def test_unhook_failure_still_attempts_remaining_hook(lifecycle, failure):
    api, _, make_guard = lifecycle
    g = make_guard()
    assert g.start()
    api.user32.UnhookWindowsHookEx.side_effect = [failure, 1]
    g.stop()
    assert api.user32.UnhookWindowsHookEx.call_count == 2
    assert g._thread is None
    assert not g.can_act()[0]


def test_stop_from_worker_never_joins_itself(lifecycle, monkeypatch):
    api, _, make_guard = lifecycle
    g = make_guard()
    assert g.start()
    worker = g._thread
    real_join = worker.join
    join = Mock(wraps=real_join)
    monkeypatch.setattr(worker, "join", join)

    def stop_in_worker():
        g.stop()
        assert g._thread is worker
        assert g._cb_mouse is not None
        return 0

    api.queues[g._native_thread_id].put(stop_in_worker)
    real_join(5)
    assert not worker.is_alive()
    join.assert_not_called()
    g.stop()
    assert g._thread is None


def test_start_timeout_cancels_but_keeps_blocked_worker(lifecycle, monkeypatch):
    api, _, make_guard = lifecycle
    g = make_guard()
    entered, release = api.gate(), api.gate()
    ready = threading.Event()

    def timed_out(timeout):
        assert entered.wait(5)
        return False

    monkeypatch.setattr(ready, "wait", timed_out)
    monkeypatch.setattr(guard.threading, "Event", Mock(side_effect=[threading.Event(), ready]))
    monkeypatch.setattr(g, "_STOP_TIMEOUT", 0)

    def install(*args):
        if args[0] == guard.WH_KEYBOARD_LL:
            entered.set()
            assert release.wait(5)
        return api.install(*args)

    api.user32.SetWindowsHookExW.side_effect = install
    assert not g.start()
    worker = g._thread
    assert worker is not None and worker.is_alive()
    assert g._cb_mouse is not None and g._cb_kb is not None
    assert not g.can_act()[0]
    assert not g.start()
    release.set()
    worker.join(5)
    g.stop()
    assert g._thread is None
    assert api.user32.UnhookWindowsHookEx.call_count == 2


def test_stop_during_startup_cannot_later_publish_success(lifecycle, monkeypatch):
    api, _, make_guard = lifecycle
    g = make_guard()
    entered, release = api.gate(), api.gate()
    results = []
    monkeypatch.setattr(g, "_STOP_TIMEOUT", 0)

    def install(*args):
        entered.set()
        assert release.wait(5)
        return api.install(*args)

    api.user32.SetWindowsHookExW.side_effect = install
    caller = threading.Thread(target=lambda: results.append(g.start()), daemon=True)
    caller.start()
    assert entered.wait(5)
    worker = g._thread
    g.stop()
    assert g._thread is worker
    release.set()
    caller.join(5)
    worker.join(5)
    assert results == [False]
    assert api.user32.SetWindowsHookExW.call_count == 1
    assert api.user32.UnhookWindowsHookEx.call_count == 1
    assert not g.can_act()[0]


def test_winapi_signatures_and_callback_preserve_pointer_width(lifecycle):
    api, _, make_guard = lifecycle
    g = make_guard()
    assert g.start()
    for ctype in (guard.LRESULT, guard.WPARAM, guard.LPARAM, guard.HHOOK, guard.HINSTANCE):
        assert ctypes.sizeof(ctype) == ctypes.sizeof(ctypes.c_void_p)
    u, k, wt = api.user32, api.kernel32, guard.wintypes
    expected = {
        u.SetWindowsHookExW: ([ctypes.c_int, guard.HOOKPROC, guard.HINSTANCE, wt.DWORD], guard.HHOOK),
        u.CallNextHookEx: ([guard.HHOOK, ctypes.c_int, guard.WPARAM, guard.LPARAM], guard.LRESULT),
        u.UnhookWindowsHookEx: ([guard.HHOOK], wt.BOOL),
        u.PeekMessageW: ([ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT], wt.BOOL),
        u.GetMessageW: ([ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT], wt.BOOL),
        u.TranslateMessage: ([ctypes.POINTER(wt.MSG)], wt.BOOL),
        u.DispatchMessageW: ([ctypes.POINTER(wt.MSG)], guard.LRESULT),
        u.PostThreadMessageW: ([wt.DWORD, wt.UINT, guard.WPARAM, guard.LPARAM], wt.BOOL),
        u.GetForegroundWindow: ([], wt.HWND),
        k.GetCurrentThreadId: ([], wt.DWORD),
        k.GetModuleHandleW: ([wt.LPCWSTR], guard.HINSTANCE),
    }
    for function, (args, result) in expected.items():
        assert function.argtypes == args
        assert function.restype is result
    assert g._cb_mouse(-1, WIDE, -WIDE) == WIDE
    u.CallNextHookEx.assert_called_with(None, -1, WIDE, -WIDE)
    assert g.stats.human_events == 0
    assert u.SetWindowsHookExW.call_args_list[0].args[2:] == (WIDE, 0)


def test_unavailable_platform_is_explicit_failure(lifecycle, monkeypatch):
    _, _, make_guard = lifecycle
    g = make_guard()
    assert g.can_act()[0]  # new 状态仍可供纯逻辑测试使用。
    monkeypatch.setattr(guard, "user32", None)
    monkeypatch.setattr(guard, "kernel32", None)
    assert not g.start()
    assert not g.can_act()[0]
    g.stop()


def test_build_guard_failure_stops_and_raises_safety_abort(monkeypatch):
    g = Mock()
    g.start.return_value = False
    constructor = Mock(return_value=g)
    monkeypatch.setattr(guard, "HumanPresenceGuard", constructor)
    with pytest.raises(SafetyAbortError, match="守卫启动失败"):
        build_guard(Config(), SimpleNamespace(hwnd=WIDE), Mock())
    assert g.method_calls == [call.bind_target(WIDE), call.start(), call.stop()]


def test_build_guard_success_binds_target_and_preserves_callback(monkeypatch):
    g, controller = Mock(), Mock()
    g.start.return_value = True
    constructor = Mock(return_value=g)
    monkeypatch.setattr(guard, "HumanPresenceGuard", constructor)
    assert build_guard(Config(), SimpleNamespace(hwnd=WIDE), controller) is g
    g.bind_target.assert_called_once_with(WIDE)
    g.start.assert_called_once()
    g.stop.assert_not_called()
    constructor.call_args.kwargs["on_human"]()
    controller.request_stop.assert_called_once_with()
    controller.release_all.assert_called_once()


@pytest.mark.parametrize("hwnd", [None, 0])
def test_build_guard_synthetic_path_is_unchanged(monkeypatch, hwnd):
    constructor = Mock()
    monkeypatch.setattr(guard, "HumanPresenceGuard", constructor)
    assert build_guard(Config(), SimpleNamespace(hwnd=hwnd), Mock()) is None
    constructor.assert_not_called()


def test_build_guard_disabled_path_is_unchanged(monkeypatch):
    constructor = Mock()
    monkeypatch.setattr(guard, "HumanPresenceGuard", constructor)
    cfg = Config()
    cfg.set("safety.guard_enabled", False)
    assert build_guard(cfg, SimpleNamespace(hwnd=WIDE), Mock()) is None
    constructor.assert_not_called()
