"""授权执行门禁的回归测试。

覆盖：无授权默认拒绝、授权字段完整性、时段/窗口/意图白名单、不可逆操作显式放行、
未知 intent 按不可逆处理、急停与解除、审计哈希链与篡改检测、控制器层 fail-closed
（含直接构造真实后端的绕过尝试）、合成后端不受影响、急停 1 秒内生效。

所有测试都不发送真实键鼠输入：真实后端通过 monkeypatch 替换 _execute。
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from astralpilot.action import authorization as auth
from astralpilot.action.base import Controller, _GATE_TOKEN
from astralpilot.action.mock import MockController
from astralpilot.core.types import Action, ActionKind

WINDOW = "崩坏：星穹铁道"
HWND = 12345


def _now() -> datetime:
    return datetime.now(timezone.utc)


@pytest.fixture()
def gate(tmp_path: Path):
    instance = auth.AuthorizationGate(tmp_path / "audit.jsonl")
    auth.set_gate(instance)
    try:
        yield instance
    finally:
        auth.set_gate(None)


def _grant(gate: auth.AuthorizationGate, **overrides):
    payload = dict(
        task="daily",
        window_title=WINDOW,
        window_hwnd=HWND,
        not_before=_now() - timedelta(minutes=1),
        not_after=_now() + timedelta(minutes=30),
        allowed_intents={"navigate", "open_menu", "claim_reward"},
        stop_conditions=("emergency_stop", "窗口丢失", "连续 3 次未知场景"),
        granted_by="user",
        reason="当轮授权测试",
        allow_irreversible=False,
    )
    payload.update(overrides)
    return gate.grant(**payload)


class _RecordingController(Controller):
    """假真实后端：requires_authorization 保持默认 True，_execute 只记录。"""

    name = "fake-real"

    def __init__(self, window_title: str | None = WINDOW, window_hwnd: int | None = HWND) -> None:
        super().__init__(humanize=False, jitter_px=0)
        self.window_title = window_title
        self.window_hwnd = window_hwnd
        self.task_id = "daily"
        self.executed: list[Action] = []

    def open(self) -> None:
        return None

    def _current_window_title(self) -> str | None:
        return self.window_title

    def _current_window_hwnd(self) -> int | None:
        return self.window_hwnd

    def _execute(self, action: Action) -> None:
        self.executed.append(action)


def _click(intent: str = "") -> Action:
    action = Action.click(100, 200, reason="test")
    action.intent = intent
    return action


# -- 门禁判定 -- #
def test_default_gate_denies_everything(gate: auth.AuthorizationGate) -> None:
    decision = gate.evaluate("navigate", window_title=WINDOW, window_hwnd=HWND, task="daily")
    assert decision.allowed is False
    assert decision.reason == "no_authorization_grant"


def test_grant_requires_every_field(gate: auth.AuthorizationGate) -> None:
    with pytest.raises(ValueError):
        _grant(gate, task="")
    with pytest.raises(ValueError):
        _grant(gate, window_title="")
    with pytest.raises(ValueError):
        _grant(gate, allowed_intents=set())
    with pytest.raises(ValueError):
        _grant(gate, stop_conditions=())
    with pytest.raises(ValueError):
        _grant(gate, granted_by="")
    with pytest.raises(ValueError):
        _grant(gate, reason="")
    with pytest.raises(ValueError):
        _grant(gate, not_after=_now() - timedelta(minutes=5))
    with pytest.raises(ValueError):
        _grant(gate, not_before=datetime.now())


def test_authorized_reversible_intent_allowed(gate: auth.AuthorizationGate) -> None:
    _grant(gate)
    decision = gate.evaluate("navigate", window_title=WINDOW, window_hwnd=HWND, task="daily")
    assert decision.allowed is True
    assert decision.reason == "authorized"
    assert decision.irreversible is False


def test_irreversible_requires_explicit_flag(gate: auth.AuthorizationGate) -> None:
    _grant(gate)
    denied = gate.evaluate("claim_reward", window_title=WINDOW, window_hwnd=HWND, task="daily")
    assert denied.allowed is False
    assert denied.reason == "irreversible_not_authorized"
    assert denied.irreversible is True

    gate.revoke("重新授权")
    _grant(gate, allow_irreversible=True)
    allowed = gate.evaluate("claim_reward", window_title=WINDOW, window_hwnd=HWND, task="daily")
    assert allowed.allowed is True


def test_unknown_intent_is_treated_as_irreversible(gate: auth.AuthorizationGate) -> None:
    _grant(gate, allowed_intents={"mystery_action"}, allow_irreversible=False)
    decision = gate.evaluate("mystery_action", window_title=WINDOW, window_hwnd=HWND, task="daily")
    assert decision.irreversible is True
    assert decision.allowed is False
    assert decision.reason == "intent_policy_missing"
    assert decision.irreversible is True


def test_untagged_and_unlisted_intents_denied(gate: auth.AuthorizationGate) -> None:
    _grant(gate)
    assert gate.evaluate("", window_title=WINDOW, window_hwnd=HWND, task="daily").reason == "untagged_action"
    assert gate.evaluate("delete_item", window_title=WINDOW, window_hwnd=HWND, task="daily").reason == "intent_not_authorized"


def test_window_and_time_checks(gate: auth.AuthorizationGate) -> None:
    _grant(gate)
    assert gate.evaluate("navigate", window_title=None, window_hwnd=HWND, task="daily").reason == "window_unknown"
    assert gate.evaluate("navigate", window_title="别的窗口", window_hwnd=HWND, task="daily").reason == "window_mismatch"

    gate.revoke("改时段")
    _grant(gate, not_before=_now() + timedelta(minutes=10), not_after=_now() + timedelta(minutes=20))
    assert gate.evaluate("navigate", window_title=WINDOW, window_hwnd=HWND, task="daily").reason == "outside_authorized_window"


def test_revoke_and_emergency_stop(gate: auth.AuthorizationGate) -> None:
    _grant(gate)
    gate.revoke("用户收回")
    assert gate.evaluate("navigate", window_title=WINDOW, window_hwnd=HWND, task="daily").reason == "no_authorization_grant"

    _grant(gate)
    gate.request_stop("急停测试")
    assert gate.stopped is True
    assert gate.evaluate("navigate", window_title=WINDOW, window_hwnd=HWND, task="daily").reason == "emergency_stop_active"
    with pytest.raises(ValueError):
        gate.clear_stop("")
    gate.clear_stop("用户确认继续")
    assert gate.evaluate("navigate", window_title=WINDOW, window_hwnd=HWND, task="daily").allowed is True


def test_load_grant_file_fails_closed(gate: auth.AuthorizationGate, tmp_path: Path) -> None:
    bad = tmp_path / "grant.json"
    bad.write_text(json.dumps({"task": "daily"}), encoding="utf-8")
    with pytest.raises((ValueError, KeyError)):
        gate.load_grant_file(bad)
    assert gate.current_grant is None


# -- 审计 -- #
def test_audit_chain_verifies_and_detects_tampering(gate: auth.AuthorizationGate) -> None:
    _grant(gate)
    gate.evaluate("navigate", window_title=WINDOW, window_hwnd=HWND, task="daily")
    gate.record({"event": "input_result", "ok": True})
    ok, message = gate.verify_audit()
    assert ok is True
    assert "条记录" in message

    lines = gate.audit_path.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(lines[1])
    tampered["allowed"] = not bool(tampered.get("allowed"))
    lines[1] = json.dumps(tampered, ensure_ascii=False, sort_keys=True)
    gate.audit_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    ok_after, reason = gate.verify_audit()
    assert ok_after is False
    assert "哈希" in reason or "链" in reason


# -- 控制器层 fail-closed -- #
def test_controller_denies_without_grant_and_never_executes(gate: auth.AuthorizationGate) -> None:
    controller = _RecordingController()
    result = controller.send(_click("navigate"))
    assert result.ok is False
    assert result.delivered is False
    assert "AuthorizationDenied" in (result.error or "")
    assert controller.executed == []


def test_controller_denies_untagged_action(gate: auth.AuthorizationGate) -> None:
    _grant(gate)
    controller = _RecordingController()
    result = controller.send(_click(""))
    assert result.ok is False
    assert controller.executed == []


def test_controller_allows_authorized_action_and_audits(gate: auth.AuthorizationGate) -> None:
    _grant(gate)
    controller = _RecordingController()
    result = controller.send(_click("navigate"))
    assert result.ok is True
    assert len(controller.executed) == 1
    events = [json.loads(line)["event"] for line in gate.audit_path.read_text(encoding="utf-8").splitlines()]
    assert "grant" in events
    assert "input_attempt" in events
    assert "input_result" in events


def test_controller_request_stop_triggers_gate_emergency_stop(gate: auth.AuthorizationGate) -> None:
    _grant(gate)
    controller = _RecordingController()
    controller.request_stop()
    assert gate.stopped is True
    result = controller.send(_click("navigate"))
    assert result.ok is False
    assert controller.executed == []


def test_real_backend_cannot_bypass_gate(gate: auth.AuthorizationGate, monkeypatch) -> None:
    """直接构造真实后端（绕过 build_controller）也必须被门禁拦住。"""
    win32ctl = pytest.importorskip("astralpilot.action.win32ctl")
    try:
        controller = win32ctl.Win32Controller(humanize=False, jitter_px=0, require_foreground=False)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"真实后端不可用：{exc}")
    calls: list[Action] = []
    monkeypatch.setattr(type(controller), "_execute", lambda self, action: calls.append(action))
    monkeypatch.setattr(type(controller), "_current_window_title", lambda self: WINDOW)
    monkeypatch.setattr(type(controller), "_current_window_hwnd", lambda self: HWND)
    controller.task_id = "daily"

    denied = controller.send(_click("navigate"))
    assert denied.ok is False
    assert calls == []

    _grant(gate)
    allowed = controller.send(_click("navigate"))
    assert allowed.ok is True
    assert len(calls) == 1


def test_mock_controller_is_not_gated(gate: auth.AuthorizationGate) -> None:
    class _Env:
        def step(self, action: Action):  # noqa: ANN001
            class _Obs:
                reward = 0.0
                done = False
                info = {"screen_id": "world"}

            return _Obs()

    controller = MockController(_Env())
    assert controller.requires_authorization is False
    result = controller.send(_click("navigate"))
    assert result.ok is True


def test_emergency_stop_aborts_inflight_wait_within_one_second(gate: auth.AuthorizationGate) -> None:
    controller = _RecordingController()
    outcome: dict[str, object] = {}

    def _run() -> None:
        outcome["result"] = controller.send(Action.wait_for(5.0, reason="long wait"))

    worker = threading.Thread(target=_run, daemon=True)
    started = time.perf_counter()
    worker.start()
    time.sleep(0.1)
    controller.request_stop()
    worker.join(timeout=2.0)
    elapsed = time.perf_counter() - started

    assert not worker.is_alive()
    assert elapsed < 1.0
    result = outcome["result"]
    assert getattr(result, "ok") is False
    assert "ControllerCancelledError" in (getattr(result, "error", "") or "")
    assert gate.stopped is True


def test_direct_move_to_is_gated(gate: auth.AuthorizationGate, monkeypatch) -> None:
    """绕过 send() 直接调用底层输入方法也必须被门禁拦住。"""
    win32ctl = pytest.importorskip("astralpilot.action.win32ctl")
    try:
        controller = win32ctl.Win32Controller(humanize=False, jitter_px=0, require_foreground=False)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"真实后端不可用：{exc}")
    calls: list[tuple] = []
    monkeypatch.setattr(type(controller), "_send", lambda self, *args, **kwargs: calls.append(args))
    monkeypatch.setattr(type(controller), "_current_window_title", lambda self: WINDOW)
    monkeypatch.setattr(type(controller), "_current_window_hwnd", lambda self: HWND)
    controller.task_id = "daily"

    with pytest.raises(auth.AuthorizationDeniedError):
        controller.move_to(10, 20, intent="navigate")
    assert calls == []

    _grant(gate)
    controller.move_to(10, 20, intent="navigate")
    assert len(calls) >= 1


def test_send_path_is_not_double_gated(gate: auth.AuthorizationGate, monkeypatch) -> None:
    """经 send() 的内部调用不重复判定，但仍必须先通过 send() 的门禁。"""
    win32ctl = pytest.importorskip("astralpilot.action.win32ctl")
    try:
        controller = win32ctl.Win32Controller(humanize=False, jitter_px=0, require_foreground=False)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"真实后端不可用：{exc}")
    calls: list[tuple] = []
    monkeypatch.setattr(type(controller), "_send", lambda self, *args, **kwargs: calls.append(args))
    monkeypatch.setattr(type(controller), "_current_window_title", lambda self: WINDOW)
    monkeypatch.setattr(type(controller), "_current_window_hwnd", lambda self: HWND)
    controller.task_id = "daily"

    action = Action.click(10, 20, reason="send-path")
    action.intent = "navigate"
    denied = controller.send(action)
    assert denied.ok is False
    assert calls == []

    _grant(gate)
    allowed = controller.send(action)
    assert allowed.ok is True
    assert len(calls) >= 1


def _real_controller(monkeypatch):
    win32ctl = pytest.importorskip("astralpilot.action.win32ctl")
    try:
        controller = win32ctl.Win32Controller(humanize=False, jitter_px=0, require_foreground=False)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"真实后端不可用：{exc}")
    monkeypatch.setattr(type(controller), "_current_window_title", lambda self: WINDOW)
    monkeypatch.setattr(type(controller), "_current_window_hwnd", lambda self: HWND)
    controller.task_id = "daily"
    return controller


def test_direct_execute_is_denied(gate: auth.AuthorizationGate, monkeypatch) -> None:
    """直接调用 _execute（绕过 send）也必须被门禁拦住。"""
    controller = _real_controller(monkeypatch)
    calls: list[tuple] = []
    monkeypatch.setattr(type(controller), "_send", lambda self, *args, **kwargs: calls.append(args))

    with pytest.raises(auth.AuthorizationDeniedError):
        controller._execute(_click("navigate"))
    assert calls == []


def test_requires_authorization_cannot_be_disabled(gate: auth.AuthorizationGate, monkeypatch) -> None:
    controller = _real_controller(monkeypatch)
    monkeypatch.setattr(type(controller), "_execute", lambda self, action: None)

    with pytest.raises(AttributeError):
        controller.requires_authorization = False  # type: ignore[misc]
    result = controller.send(_click("navigate"))
    assert result.ok is False
    assert "AuthorizationDenied" in (result.error or "")


def test_release_is_audited_but_not_blocked(gate: auth.AuthorizationGate, monkeypatch) -> None:
    """释放按键属于安全动作：无授权也必须能执行，但必须留下审计。"""
    controller = _real_controller(monkeypatch)
    monkeypatch.setattr(type(controller), "_key_event", lambda self, key, up=False: None)
    monkeypatch.setattr(type(controller), "_send", lambda self, *args, **kwargs: None)

    controller.release_all()

    events = [json.loads(line)["event"] for line in gate.audit_path.read_text(encoding="utf-8").splitlines()]
    assert "release" in events


def test_concurrent_direct_call_during_authorized_send_is_denied(
    gate: auth.AuthorizationGate, monkeypatch
) -> None:
    """授权标志必须是线程局部：另一线程的直连调用不能借用本线程的授权。"""
    controller = _real_controller(monkeypatch)
    started = threading.Event()
    release = threading.Event()

    def _blocking(self, action):  # noqa: ANN001
        started.set()
        release.wait(timeout=5)

    monkeypatch.setattr(type(controller), "_execute", _blocking)
    _grant(gate)

    worker = threading.Thread(target=lambda: controller.send(_click("navigate")), daemon=True)
    worker.start()
    try:
        assert started.wait(timeout=2)
        with pytest.raises(auth.AuthorizationDeniedError):
            controller.move_to(10, 20, intent="claim_reward")
    finally:
        release.set()
        worker.join(timeout=3)


def test_verify_audit_min_entries_detects_truncation(gate: auth.AuthorizationGate) -> None:
    _grant(gate)
    gate.record({"event": "probe"})
    ok, _ = gate.verify_audit(min_entries=2)
    assert ok is True

    lines = gate.audit_path.read_text(encoding="utf-8").splitlines()
    gate.audit_path.write_text("\n".join(lines[:1]) + "\n", encoding="utf-8")
    truncated_ok, _ = gate.verify_audit(min_entries=2)
    assert truncated_ok is False

    gate.audit_path.unlink()
    missing_ok, message = gate.verify_audit(min_entries=1)
    assert missing_ok is False
    assert "缺失" in message


def test_synthetic_and_execution_flags_cannot_be_forged(gate: auth.AuthorizationGate, monkeypatch) -> None:
    controller = _real_controller(monkeypatch)
    with pytest.raises(AttributeError):
        controller._synthetic = True  # type: ignore[misc]
    with pytest.raises(TypeError):
        type(controller)._synthetic = True  # type: ignore[misc]
    with pytest.raises(AttributeError):
        controller._in_authorized_execute = True  # type: ignore[misc]


def test_low_level_input_methods_are_gated(gate: auth.AuthorizationGate, monkeypatch) -> None:
    controller = _real_controller(monkeypatch)
    with pytest.raises(auth.AuthorizationDeniedError):
        controller._send()
    with pytest.raises(auth.AuthorizationDeniedError):
        controller._key_event("w")
    with pytest.raises(auth.AuthorizationDeniedError):
        controller._type_text("abc")

    win32ctl = pytest.importorskip("astralpilot.action.win32ctl")
    background = win32ctl.BackgroundController(123, humanize=False)
    monkeypatch.setattr(background, "_current_window_title", lambda: WINDOW)
    monkeypatch.setattr(background, "_current_window_hwnd", lambda: HWND)
    with pytest.raises(auth.AuthorizationDeniedError):
        background._post(0x0201, 0, 0)


def test_intent_is_bound_to_action_kind(gate: auth.AuthorizationGate) -> None:
    _grant(gate)
    decision = gate.evaluate(
        "navigate",
        window_title=WINDOW,
        window_hwnd=HWND,
        action_kind=ActionKind.WAIT,
        task="daily",
    )
    assert decision.allowed is False
    assert decision.reason == "action_kind_not_allowed_for_intent"


def test_window_handle_is_required_and_must_match(gate: auth.AuthorizationGate) -> None:
    _grant(gate)
    assert gate.evaluate("navigate", window_title=WINDOW, window_hwnd=None).reason == "window_handle_unknown"
    assert gate.evaluate("navigate", window_title=WINDOW, window_hwnd=999).reason == "window_handle_mismatch"


def test_allow_irreversible_uses_strict_bool(gate: auth.AuthorizationGate) -> None:
    _grant(gate, allow_irreversible="false")
    assert gate.current_grant is not None
    assert gate.current_grant.allow_irreversible is False
    _grant(gate, allow_irreversible="true")
    assert gate.current_grant is not None
    assert gate.current_grant.allow_irreversible is True


def test_audit_write_failure_fails_closed(gate: auth.AuthorizationGate) -> None:
    gate.audit_path.mkdir()
    with pytest.raises(OSError):
        _grant(gate)
    assert gate.current_grant is None
    decision = gate.evaluate("navigate", window_title=WINDOW, window_hwnd=HWND, task="daily")
    assert decision.allowed is False
    assert decision.reason == "audit_unavailable"


def test_clear_stop_audit_failure_keeps_stopped(gate: auth.AuthorizationGate, monkeypatch) -> None:
    _grant(gate)
    gate.request_stop("test")

    def _fail(_event):  # noqa: ANN001
        raise OSError("audit unavailable")

    monkeypatch.setattr(gate, "_append", _fail)
    with pytest.raises(OSError):
        gate.clear_stop("test")
    assert gate.stopped is True

# --------------------------------------------------------------------------- #
# round03：复审残留的闭环回归（每条对应一条复审失败项）
# --------------------------------------------------------------------------- #
def test_grant_requires_enforceable_stop_condition(gate: auth.AuthorizationGate) -> None:
    """停止条件必须可执行：只写自由文本等于没写。"""
    with pytest.raises(ValueError):
        _grant(gate, stop_conditions=("窗口丢失",))
    grant = _grant(gate, stop_conditions=("emergency_stop", "窗口丢失"))
    assert "emergency_stop" in grant.stop_conditions


def test_authorization_is_bound_to_task(gate: auth.AuthorizationGate) -> None:
    """授权必须绑定任务：换了任务就不能用同一份授权。"""
    _grant(gate, task="daily")
    assert gate.evaluate("navigate", window_title=WINDOW, window_hwnd=HWND,
                         task="chest").reason == "task_not_authorized"
    assert gate.evaluate("navigate", window_title=WINDOW, window_hwnd=HWND,
                         task=None).reason == "task_not_authorized"
    assert gate.evaluate("navigate", window_title=WINDOW, window_hwnd=HWND,
                         task="daily").allowed is True


def test_audit_chain_truncation_fails_closed_at_runtime(gate: auth.AuthorizationGate) -> None:
    """审计文件被删/被截断后，运行中的门禁必须拒绝继续放行。"""
    _grant(gate)
    gate.record({"event": "probe"})
    assert gate.evaluate("navigate", window_title=WINDOW, window_hwnd=HWND,
                         task="daily").allowed is True
    gate.audit_path.unlink()
    decision = gate.evaluate("navigate", window_title=WINDOW, window_hwnd=HWND, task="daily")
    assert decision.allowed is False
    assert decision.reason == "audit_unavailable"


def test_audit_tampering_fails_closed_at_runtime(gate: auth.AuthorizationGate) -> None:
    """审计内容被篡改后，判定必须发现并 fail-closed。"""
    _grant(gate)
    gate.record({"event": "probe"})
    lines = gate.audit_path.read_text(encoding="utf-8").splitlines()
    entry = json.loads(lines[-1])
    entry["event"] = "tampered"
    lines[-1] = json.dumps(entry, ensure_ascii=False, sort_keys=True)
    gate.audit_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    decision = gate.evaluate("navigate", window_title=WINDOW, window_hwnd=HWND, task="daily")
    assert decision.allowed is False
    assert decision.reason == "audit_unavailable"


def test_subclass_cannot_shadow_gate_attributes() -> None:
    """子类不得在类体里影子化门禁属性（否则等于自己把门禁拆了）。"""
    with pytest.raises(TypeError):
        class _BadRequires(Controller):  # noqa: N801
            requires_authorization = False

    with pytest.raises(TypeError):
        class _BadExecute(Controller):  # noqa: N801
            _in_authorized_execute = True

    with pytest.raises(TypeError):
        class _BadRelease(Controller):  # noqa: N801
            _in_release = True


def test_auth_state_cannot_be_forged(gate: auth.AuthorizationGate) -> None:
    """门禁状态改不动：__dict__ 覆盖无效、跨线程不共享、进入需要内部令牌。"""
    controller = _RecordingController()
    controller.__dict__["_auth_state"] = threading.local()
    assert controller._in_authorized_execute is False

    with pytest.raises(AttributeError):
        controller._auth_state.active = True  # type: ignore[misc]
    with pytest.raises(AttributeError):
        controller._auth_state.action_intent = "navigate"  # type: ignore[misc]

    controller._enter_authorized_execution("navigate", _token=_GATE_TOKEN)
    seen: dict[str, object] = {}

    def _worker() -> None:
        seen["active"] = controller._in_authorized_execute

    thread = threading.Thread(target=_worker)
    thread.start()
    thread.join()
    assert seen["active"] is False

    controller._exit_authorized_execution()
    with pytest.raises(AttributeError):
        controller._auth_state = threading.local()  # type: ignore[misc]

    with pytest.raises(auth.AuthorizationDeniedError):
        controller._enter_authorized_execution("navigate")  # 缺内部令牌
    assert controller._in_authorized_execute is False


def test_subclass_cannot_override_enforcement_methods() -> None:
    """执行点方法也必须纳入保留名：子类覆写它等于把门禁变成空操作。"""
    for body in ("_require_authorized_or_release",
                 "_require_target_window_current",
                 "_authorize_direct",
                 "_direct_scope"):
        with pytest.raises(TypeError):
            exec(f"class Bad(Controller):\n    def {body}(self, *a, **k):\n        return None\n",
                 {"Controller": Controller})  # noqa: S102


def test_audit_deleted_between_authorize_and_delivery_is_denied(
    gate: auth.AuthorizationGate, monkeypatch,
) -> None:
    """判定通过后、交付前审计文件被删：这一次输入必须拒绝。"""
    win32ctl = pytest.importorskip("astralpilot.action.win32ctl")
    controller = win32ctl.Win32Controller(humanize=False, jitter_px=0, require_foreground=False)
    sent: list[tuple] = []
    monkeypatch.setattr(type(controller), "_send", lambda self, *args, **kwargs: sent.append(args))
    monkeypatch.setattr(type(controller), "_current_window_title", lambda self: WINDOW)
    monkeypatch.setattr(type(controller), "_current_window_hwnd", lambda self: HWND)
    controller.task_id = "daily"
    _grant(gate)

    original_evaluate = gate.evaluate

    def _evaluate_then_break(*args, **kwargs):  # noqa: ANN002, ANN003
        decision = original_evaluate(*args, **kwargs)
        gate.audit_path.unlink()  # 判定之后、交付之前，审计文件被删
        return decision

    monkeypatch.setattr(gate, "evaluate", _evaluate_then_break)
    result = controller.send(_click("navigate"))
    assert result.ok is False
    assert "audit_unavailable" in (result.error or "")
    assert sent == [], "审计链已断时不得下发任何输入"


def test_token_path_leaves_audit_trace(gate: auth.AuthorizationGate) -> None:
    """令牌可被 import，所以经令牌进入门禁状态必须留痕（绕开 send() 也不例外）。"""
    controller = _RecordingController()
    controller._enter_authorized_execution("navigate", _token=_GATE_TOKEN)
    events = [json.loads(line)["event"]
              for line in gate.audit_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert "gate_state" in events
    assert controller._in_authorized_execute is True
    controller._exit_authorized_execution()


def test_subclass_cannot_override_authorization_hook() -> None:
    """授权判定与交付前审计复检也必须纳入保留名（复审新发现）。"""
    for name in ("_authorize", "_audit_chain_intact", "_record_delivery", "_safe_record_delivery"):
        with pytest.raises(TypeError):
            exec(f"class Bad(Controller):\n    def {name}(self, *a, **k):\n        return None\n",
                 {"Controller": Controller})  # noqa: S102


def test_controller_side_forgery_cannot_open_the_gate(gate: auth.AuthorizationGate) -> None:
    """控制器侧的任何改写都不能打开门禁：权威状态在策略模块里。"""
    controller = _RecordingController()
    attempts = []
    try:
        controller.__dict__["_auth_state"] = threading.local()
    except Exception as exc:  # noqa: BLE001
        attempts.append(f"dict:{type(exc).__name__}")
    try:
        controller._auth_state.active = True  # type: ignore[misc]
    except AttributeError:
        attempts.append("view:active")
    try:
        controller._auth_state.action_intent = "navigate"  # type: ignore[misc]
    except AttributeError:
        attempts.append("view:intent")
    assert controller._in_authorized_execute is False
    result = controller.send(_click("navigate"))
    assert result.ok is False
    assert controller.executed == []


def test_release_mode_rejects_key_down(gate: auth.AuthorizationGate, monkeypatch) -> None:
    """释放模式只允许 key-up：按下方向必须被拒绝。"""
    win32ctl = pytest.importorskip("astralpilot.action.win32ctl")
    controller = win32ctl.Win32Controller(humanize=False, jitter_px=0)
    monkeypatch.setattr(type(controller), "_send", lambda self, *args, **kwargs: None)
    controller._enter_release(_token=_GATE_TOKEN)
    with pytest.raises(auth.AuthorizationDeniedError):
        controller._key_event("w", up=False)


def test_release_mode_input_guard_rejects_button_down(gate: auth.AuthorizationGate) -> None:
    """释放模式禁止 mouse-down：只看方向位，不下发真实输入。"""
    win32ctl = pytest.importorskip("astralpilot.action.win32ctl")
    controller = win32ctl.Win32Controller(humanize=False, jitter_px=0)
    controller._enter_release(_token=_GATE_TOKEN)
    down = controller._mouse_input(0, 0, win32ctl.MOUSEEVENTF_LEFTDOWN)
    with pytest.raises(auth.AuthorizationDeniedError):
        controller._assert_release_only([down])
    up = controller._mouse_input(0, 0, win32ctl.MOUSEEVENTF_LEFTUP)
    controller._assert_release_only([up])


def test_release_happens_even_if_audit_write_fails(gate: auth.AuthorizationGate, monkeypatch) -> None:
    """审计写失败不得把按键卡住：先物理释放，再写审计。"""
    win32ctl = pytest.importorskip("astralpilot.action.win32ctl")
    controller = win32ctl.Win32Controller(humanize=False, jitter_px=0)
    released: list[str] = []
    monkeypatch.setattr(type(controller), "_key_event",
                        lambda self, key, up=False: released.append(f"{key}:{up}"))
    monkeypatch.setattr(type(controller), "_send", lambda self, *args, **kwargs: None)
    controller._held.add("w")

    def _fail(*_args, **_kwargs):  # noqa: ANN002, ANN003
        raise OSError("audit unavailable")

    monkeypatch.setattr("astralpilot.action.authorization.record_release", _fail)
    controller.close()
    assert released == ["w:True"], "审计失败时也必须先释放按键"
    assert controller._held == set()


def test_authorized_direct_entry_is_usable(gate: auth.AuthorizationGate, monkeypatch) -> None:
    """已授权的直连执行要真能下发：不能被嵌套的空 intent 二次拒绝。"""
    win32ctl = pytest.importorskip("astralpilot.action.win32ctl")
    controller = win32ctl.Win32Controller(humanize=False, jitter_px=0, require_foreground=False)
    calls: list[tuple] = []
    monkeypatch.setattr(type(controller), "_send", lambda self, *args, **kwargs: calls.append(args))
    monkeypatch.setattr(type(controller), "_current_window_title", lambda self: WINDOW)
    monkeypatch.setattr(type(controller), "_current_window_hwnd", lambda self: HWND)
    controller.task_id = "daily"
    _grant(gate)

    action = Action.click(10, 20, reason="direct")
    action.intent = "navigate"
    controller._execute(action)
    assert calls, "已授权的直连执行应能真正下发"


def test_delivery_revalidates_window_binding(gate: auth.AuthorizationGate, monkeypatch) -> None:
    """交付前必须重验窗口：授权后切走前台要被拒绝。"""
    win32ctl = pytest.importorskip("astralpilot.action.win32ctl")
    controller = win32ctl.Win32Controller(humanize=False, jitter_px=0, require_foreground=False)
    sent: list[tuple] = []
    monkeypatch.setattr(type(controller), "_send", lambda self, *args, **kwargs: sent.append(args))
    monkeypatch.setattr(type(controller), "_current_window_title", lambda self: WINDOW)
    monkeypatch.setattr(type(controller), "_current_window_hwnd", lambda self: HWND)
    controller.task_id = "daily"
    _grant(gate)

    action = Action.click(10, 20, reason="switch")
    action.intent = "navigate"
    controller._execute(action)
    assert sent

    monkeypatch.setattr(type(controller), "_current_window_hwnd", lambda self: 67890)
    with pytest.raises(auth.AuthorizationDeniedError):
        controller._execute(Action.click(11, 21, reason="switch"))

