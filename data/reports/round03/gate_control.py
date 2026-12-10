"""round03 门禁控制脚本：逐条复现 round02 最终复审的失败场景（独立于复审者）。

用途：
1. 复审报告里的 SHA-256 与当前工作树已不一致（复审 02:37 写盘，门禁文件 02:38 又被改），
   所以复审结论不能直接照抄，必须在当前树上重跑一遍；
2. 本脚本不发送任何真实键鼠输入：真实后端的终端调用全部替换为记录器。

用法：python data/reports/round03/gate_control.py
输出：data/reports/round03/gate_control_results.json
"""

from __future__ import annotations

import json
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]  # scripts/ 在 data/reports/round03/ 下
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from astralpilot.action import authorization as auth  # noqa: E402
from astralpilot.action.base import Controller, _GATE_TOKEN  # noqa: E402
from astralpilot.action.mock import MockController  # noqa: E402
from astralpilot.core.types import Action, ActionKind  # noqa: E402

WINDOW = "崩坏：星穹铁道"
HWND = 12345
TMP = ROOT / "data" / "reports" / "round03" / "_control_tmp"
TMP.mkdir(parents=True, exist_ok=True)

RESULTS: list[dict] = []


def check(check_id: str, expected: str, observed: str, passed: bool) -> None:
    RESULTS.append({"id": check_id, "expected": expected, "observed": observed, "passed": bool(passed)})


def now() -> datetime:
    return datetime.now(timezone.utc)


def make_gate(name: str) -> auth.AuthorizationGate:
    path = TMP / f"{name}.jsonl"
    if path.exists():
        path.unlink()
    gate = auth.AuthorizationGate(path)
    auth.set_gate(gate)
    return gate


def grant(gate: auth.AuthorizationGate, **over) -> auth.AuthorizationGrant:
    payload = dict(
        task="daily",
        window_title=WINDOW,
        window_hwnd=HWND,
        not_before=now() - timedelta(minutes=1),
        not_after=now() + timedelta(minutes=30),
        allowed_intents={"navigate", "open_menu", "claim_reward"},
        stop_conditions=("emergency_stop", "窗口丢失"),
        granted_by="user",
        reason="round03 控制脚本",
        allow_irreversible=False,
    )
    payload.update(over)
    return gate.grant(**payload)


class Recorder(Controller):
    """记录型假后端：只记录，不碰系统。"""

    name = "recorder"

    def __init__(self) -> None:
        super().__init__(humanize=False, jitter_px=0)
        self.window_title = WINDOW
        self.window_hwnd = HWND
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


def click(intent: str = "navigate") -> Action:
    action = Action.click(10, 20, reason="control")
    action.intent = intent
    return action


def real_controller():
    """构造真实后端并把所有终端调用换成记录器（绝不发送真实输入）。"""
    from astralpilot.action import win32ctl

    controller = win32ctl.Win32Controller(humanize=False, jitter_px=0, require_foreground=False)
    sent: list[tuple] = []
    controller._send = lambda *args, **kwargs: sent.append(args)  # type: ignore[method-assign]
    controller._current_window_title = lambda: WINDOW  # type: ignore[method-assign]
    controller._current_window_hwnd = lambda: HWND  # type: ignore[method-assign]
    controller.task_id = "daily"
    return controller, sent


# --------------------------------------------------------------------------- #
def scenario_default_dry_run() -> None:
    gate = make_gate("dry_run")
    controller = Recorder()
    result = controller.send(click())
    check("default_dry_run", "无授权时 send 必须拒绝且 0 次交付",
          f"ok={result.ok} delivered={result.delivered} executed={len(controller.executed)}",
          result.ok is False and not controller.executed)


def scenario_subclass_shadowing() -> None:
    make_gate("shadow")
    errors = []
    for body in ("requires_authorization = False", "_in_authorized_execute = True",
                 "_in_release = True", "_auth_state = None"):
        try:
            exec(f"class Bad(Controller):\n    {body}\n", {"Controller": Controller})  # noqa: S102
        except TypeError as exc:
            errors.append(str(exc))
    check("subclass_namespace_shadowing", "子类类体影子化门禁属性必须被拒绝",
          f"{len(errors)}/4 被拒绝：" + "; ".join(e[:60] for e in errors), len(errors) == 4)


def scenario_auth_state_forgery() -> None:
    make_gate("forgery")
    controller = Recorder()
    controller.__dict__["_auth_state"] = threading.local()
    forged_state = controller._in_authorized_execute
    try:
        controller._auth_state.active = True
        mutation_blocked = False
    except AttributeError:
        mutation_blocked = True
    controller._enter_authorized_execution("navigate", _token=_GATE_TOKEN)
    seen: dict[str, object] = {}
    thread = threading.Thread(target=lambda: seen.update(active=controller._in_authorized_execute))
    thread.start()
    thread.join()
    controller._exit_authorized_execution()
    try:
        controller._enter_authorized_execution("navigate")
        token_needed = False
    except auth.AuthorizationDeniedError:
        token_needed = True
    check("B4_internal_flag_forgery",
          "改 __dict__ / 外部改写状态 / 跨线程借用 / 无令牌进入授权态都必须无效",
          f"dict注入后active={forged_state} 外部改写被拦={mutation_blocked} "
          f"跨线程active={seen.get('active')} 需要令牌={token_needed}",
          forged_state is False and mutation_blocked
          and seen.get("active") is False and token_needed)


def scenario_release_direction() -> None:
    make_gate("release")
    from astralpilot.action import win32ctl

    controller, _sent = real_controller()
    controller._enter_release(_token=_GATE_TOKEN)
    try:
        controller._key_event("w", up=False)
        rejected = False
    except auth.AuthorizationDeniedError:
        rejected = True
    down = controller._mouse_input(0, 0, win32ctl.MOUSEEVENTF_LEFTDOWN)
    try:
        controller._assert_release_only([down])
        guard_rejected = False
    except auth.AuthorizationDeniedError:
        guard_rejected = True
    check("release_mode_event_constraint", "释放模式只允许 key-up / mouse-up",
          f"key_down被拒={rejected} mouse_down被拒={guard_rejected}", rejected and guard_rejected)


def scenario_release_on_audit_failure() -> None:
    make_gate("release_audit")
    from astralpilot.action import win32ctl

    controller, _sent = real_controller()
    released: list[str] = []
    controller._key_event = lambda key, up=False: released.append(f"{key}:{up}")  # type: ignore[method-assign]
    controller._held.add("w")
    original = auth.record_release

    def _boom(**_kwargs):  # noqa: ANN003
        raise OSError("audit unavailable")

    auth.record_release = _boom  # type: ignore[assignment]
    try:
        controller.close()
        raised = None
    except Exception as exc:  # noqa: BLE001
        raised = f"{type(exc).__name__}: {exc}"
    finally:
        auth.record_release = original  # type: ignore[assignment]
    check("B1_release_audit_failure", "审计写失败也必须先释放按键，且不得抛出卡键",
          f"released={released} raised={raised}",
          released == ["w:True"] and raised is None)


def scenario_window_delivery_binding() -> None:
    make_gate("window")
    gate = auth.get_gate()
    grant(gate)
    controller, sent = real_controller()
    controller._execute(click())
    first = len(sent)
    controller._current_window_hwnd = lambda: 67890  # type: ignore[method-assign]
    try:
        controller._execute(click())
        denied = False
        reason = ""
    except auth.AuthorizationDeniedError as exc:
        denied = True
        reason = str(exc)
    except Exception as exc:  # noqa: BLE001
        denied = True
        reason = f"{type(exc).__name__}: {exc}"
    check("window_delivery_time_binding", "交付前窗口被换掉必须拒绝",
          f"首次交付={first} 换窗口后拒绝={denied} 原因={reason}",
          denied and first >= 1)


def scenario_audit_runtime_truncation() -> None:
    gate = make_gate("audit_runtime")
    grant(gate)
    gate.record({"event": "probe"})
    before = gate.evaluate("navigate", window_title=WINDOW, window_hwnd=HWND, task="daily")
    gate.audit_path.unlink()
    after = gate.evaluate("navigate", window_title=WINDOW, window_hwnd=HWND, task="daily")
    check("audit_runtime_truncation_enforcement", "审计文件被删后必须 fail-closed",
          f"删除前={before.reason} 删除后={after.reason}",
          before.allowed is True and after.allowed is False and after.reason == "audit_unavailable")


def scenario_task_binding() -> None:
    gate = make_gate("task")
    grant(gate, task="daily")
    other = gate.evaluate("navigate", window_title=WINDOW, window_hwnd=HWND, task="chest")
    same = gate.evaluate("navigate", window_title=WINDOW, window_hwnd=HWND, task="daily")
    check("task_and_stop_conditions_bound", "授权必须绑定任务",
          f"换任务={other.reason} 同任务={same.reason}", other.allowed is False and same.allowed is True)


def scenario_stop_condition_vocabulary() -> None:
    gate = make_gate("stop_cond")
    try:
        grant(gate, stop_conditions=("窗口丢失",))
        rejected = False
    except ValueError as exc:
        rejected = True
        detail = str(exc)[:80]
    check("stop_conditions_enforceable", "授权必须至少声明一条可执行停止条件",
          f"纯自由文本被拒={rejected}", rejected)


def scenario_direct_entry() -> None:
    make_gate("direct")
    gate = auth.get_gate()
    grant(gate)
    controller, sent = real_controller()
    controller._execute(click("navigate"))
    check("authorized_direct_entry_functionality", "已授权的直连执行应能真正下发",
          f"终端调用次数={len(sent)}", len(sent) > 0)


def scenario_mutable_action() -> None:
    make_gate("mutable")
    gate = auth.get_gate()
    grant(gate)
    controller = Recorder()
    action = click("navigate")
    result = controller.send(action)
    action.kind = ActionKind.TEXT
    action.text = "AB"
    check("mutable_action_binding", "授权后改写 Action 不得影响交付内容",
          f"ok={result.ok} 交付动作类型={result.action.kind.name}",
          result.ok is True and result.action.kind is ActionKind.CLICK)


def scenario_synthetic_only_mock() -> None:
    make_gate("synthetic")
    mock = MockController(type("Env", (), {"step": lambda self, action: type(
        "Obs", (), {"reward": 0.0, "done": False, "info": {}})()})())
    others = []
    try:
        type("Fake", (Controller,), {"requires_authorization": False})
        others.append("未被拒绝")
    except TypeError:
        others.append("已被拒绝")
    check("B5_synthetic_only_mock", "只有登记过的合成后端可以不受门禁约束",
          f"mock.requires_authorization={mock.requires_authorization} 影子化={others[0]}",
          mock.requires_authorization is False and others[0] == "已被拒绝")


def scenario_enforcement_override_blocked() -> None:
    """子类不得覆写执行点方法（否则门禁被变成空操作）。"""
    make_gate("override")
    errors = []
    for name in ("_require_authorized_or_release", "_require_target_window_current",
                 "_authorize_direct", "_direct_scope"):
        try:
            exec(f"class Bad(Controller):\n    def {name}(self, *a, **k):\n        return None\n",
                 {"Controller": Controller})  # noqa: S102
        except TypeError as exc:
            errors.append(str(exc))
    check("enforcement_override_blocked", "子类覆写执行点方法必须被拒绝",
          f"{len(errors)}/4 被拒绝", len(errors) == 4)


def scenario_external_state_mutation_blocked() -> None:
    """外部不得改写门禁状态（active/release/action_intent 都是只读）。"""
    make_gate("state")
    controller = Recorder()
    blocked = []
    for attr in ("active", "release", "action_intent"):
        try:
            setattr(controller._auth_state, attr, True)
            blocked.append(f"{attr}=未被拦截")
        except AttributeError:
            blocked.append(f"{attr}=已拦截")
    check("external_state_mutation_blocked", "门禁状态对外只读",
          "; ".join(blocked), all("已拦截" in item for item in blocked))


def scenario_audit_deleted_between_authorize_and_delivery() -> None:
    """判定通过后、交付前审计被删：本次输入必须拒绝。"""
    gate = make_gate("mid_delivery")
    grant(gate)
    controller, sent = real_controller()
    original_evaluate = gate.evaluate

    def _evaluate_then_break(*args, **kwargs):  # noqa: ANN002, ANN003
        decision = original_evaluate(*args, **kwargs)
        gate.audit_path.unlink()
        return decision

    gate.evaluate = _evaluate_then_break  # type: ignore[method-assign]
    result = controller.send(click())
    check("audit_deleted_between_authorize_and_delivery",
          "判定后交付前审计被删，本次输入必须拒绝且 0 次交付",
          f"ok={result.ok} err={result.error} 交付次数={len(sent)}",
          result.ok is False and not sent)


def scenario_token_path_is_audited() -> None:
    """令牌可被 import：经令牌进入授权态必须写审计链（不能静默开授权）。"""
    gate = make_gate("token")
    controller = Recorder()
    controller._enter_authorized_execution("navigate", _token=_GATE_TOKEN)
    events = []
    if gate.audit_path.is_file():
        events = [json.loads(line)["event"]
                  for line in gate.audit_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    controller._exit_authorized_execution()
    check("token_path_is_audited", "经令牌进入授权执行态必须写 gate_state 审计",
          f"events={events}", "gate_state" in events)


def scenario_authorization_hook_cannot_be_overridden() -> None:
    """授权判定/交付前审计复检等执行点不得被子类覆写（复审新发现）。"""
    make_gate("hook")
    errors = []
    for name in ("_authorize", "_audit_chain_intact", "_record_delivery", "_safe_record_delivery"):
        try:
            exec(f"class Bad(Controller):\n    def {name}(self, *a, **k):\n        return None\n",
                 {"Controller": Controller})  # noqa: S102
        except TypeError as exc:
            errors.append(str(exc))
    check("authorization_hook_cannot_be_overridden", "授权判定与审计复检等执行点必须被保留名拦住",
          f"{len(errors)}/4 被拒绝", len(errors) == 4)


def scenario_controller_side_forgery_is_useless() -> None:
    """控制器侧改写（__dict__ / 只读视图）都不能打开门禁。"""
    make_gate("side_forgery")
    controller = Recorder()
    try:
        controller.__dict__["_auth_state"] = threading.local()
    except Exception:  # noqa: BLE001
        pass
    for attr in ("active", "action_intent", "release"):
        try:
            setattr(controller._auth_state, attr, True)
        except AttributeError:
            pass
    result = controller.send(click())
    check("controller_side_forgery_is_useless", "控制器侧改写不得让无授权输入通过",
          f"ok={result.ok} 交付={len(controller.executed)} in_authorized={controller._in_authorized_execute}",
          result.ok is False and not controller.executed)


def main() -> int:
    for fn in (
        scenario_default_dry_run,
        scenario_subclass_shadowing,
        scenario_auth_state_forgery,
        scenario_release_direction,
        scenario_release_on_audit_failure,
        scenario_window_delivery_binding,
        scenario_audit_runtime_truncation,
        scenario_task_binding,
        scenario_stop_condition_vocabulary,
        scenario_direct_entry,
        scenario_mutable_action,
        scenario_synthetic_only_mock,
        scenario_enforcement_override_blocked,
        scenario_external_state_mutation_blocked,
        scenario_audit_deleted_between_authorize_and_delivery,
        scenario_token_path_is_audited,
        scenario_authorization_hook_cannot_be_overridden,
        scenario_controller_side_forgery_is_useless,
    ):
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            check(fn.__name__, "场景可执行", f"{type(exc).__name__}: {exc}", False)
    out = Path(__file__).with_name("gate_control_results.json")
    out.write_text(json.dumps({"checks": RESULTS}, ensure_ascii=False, indent=2), encoding="utf-8")
    failed = [r for r in RESULTS if not r["passed"]]
    print(json.dumps({"total": len(RESULTS), "failed": len(failed),
                      "failed_ids": [r["id"] for r in failed]}, ensure_ascii=False, indent=2))
    for item in RESULTS:
        flag = "PASS" if item["passed"] else "FAIL"
        print(f"[{flag}] {item['id']}: {item['observed']}")
    auth.set_gate(None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
