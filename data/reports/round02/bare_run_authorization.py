"""round02 裸跑：授权执行门禁的可观察行为。

安全边界：本脚本不发送任何真实键鼠输入。真实后端 Win32Controller 的 _execute 被
替换为只记录调用的桩，因此“是否真的下发到设备”可以被观测，而不会真的动鼠标键盘。

输出：data/reports/round02/bare_run_summary.json 与 bare_run_audit.jsonl
"""

from __future__ import annotations

import json
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from astralpilot.action import authorization as auth  # noqa: E402
from astralpilot.action.win32ctl import Win32Controller  # noqa: E402
from astralpilot.core.types import Action  # noqa: E402

OUT = ROOT / "data/reports/round02"
WINDOW = "测试窗口"
HWND = 12345


def _click(intent: str) -> Action:
    action = Action.click(640, 360, reason="bare-run")
    action.intent = intent
    return action


def _controller() -> tuple[Win32Controller, list[Action]]:
    controller = Win32Controller(humanize=False, jitter_px=0, require_foreground=False)
    executed: list[Action] = []
    controller._execute = lambda action: executed.append(action)  # noqa: SLF001
    controller._current_window_title = lambda: WINDOW  # noqa: SLF001
    controller._current_window_hwnd = lambda: HWND  # noqa: SLF001
    return controller, executed


def _grant(gate: auth.AuthorizationGate, *, allow_irreversible: bool) -> None:
    now = datetime.now(timezone.utc)
    gate.grant(
        task="daily",
        window_title=WINDOW,
        window_hwnd=HWND,
        not_before=now - timedelta(minutes=1),
        not_after=now + timedelta(minutes=10),
        allowed_intents={"navigate", "claim_reward"},
        stop_conditions=("窗口丢失", "连续 3 次未知场景"),
        granted_by="bare-run",
        reason="round02 裸跑演示",
        allow_irreversible=allow_irreversible,
    )


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    audit_path = OUT / "bare_run_audit.jsonl"
    if audit_path.exists():
        audit_path.unlink()
    gate = auth.AuthorizationGate(audit_path)
    auth.set_gate(gate)

    summary: dict[str, object] = {"mode": "round02_bare_run", "real_input_sent": False}

    controller, executed = _controller()
    denied = controller.send(_click("navigate"))
    summary["no_grant"] = {
        "ok": denied.ok,
        "delivered": denied.delivered,
        "error": denied.error,
        "executed_count": len(executed),
    }

    _grant(gate, allow_irreversible=False)
    allowed = controller.send(_click("navigate"))
    irreversible_denied = controller.send(_click("claim_reward"))
    summary["grant_without_irreversible"] = {
        "navigate_ok": allowed.ok,
        "navigate_executed": len(executed),
        "claim_reward_ok": irreversible_denied.ok,
        "claim_reward_error": irreversible_denied.error,
        "executed_count": len(executed),
    }

    gate.revoke("演示不可逆放行")
    _grant(gate, allow_irreversible=True)
    irreversible_allowed = controller.send(_click("claim_reward"))
    summary["grant_with_irreversible"] = {
        "claim_reward_ok": irreversible_allowed.ok,
        "executed_count": len(executed),
    }

    gate.request_stop("裸跑急停")
    after_stop = controller.send(_click("navigate"))
    summary["after_emergency_stop"] = {
        "ok": after_stop.ok,
        "error": after_stop.error,
        "executed_count": len(executed),
    }

    controller2, _ = _controller()
    gate.clear_stop("裸跑解除急停")
    outcome: dict[str, object] = {}
    wait_action = Action.wait_for(5.0, reason="in-flight wait")

    def _run() -> None:
        outcome["result"] = controller2.send(wait_action)

    worker = threading.Thread(target=_run, daemon=True)
    started = time.perf_counter()
    worker.start()
    time.sleep(0.1)
    controller2.request_stop()
    worker.join(timeout=2.0)
    latency = time.perf_counter() - started
    result = outcome.get("result")
    summary["emergency_stop_latency"] = {
        "seconds": round(latency, 4),
        "within_one_second": latency < 1.0,
        "result_ok": getattr(result, "ok", None),
        "result_error": getattr(result, "error", None),
    }

    gate.clear_stop("裸跑验证直连门禁前解除急停")
    gate.revoke("裸跑验证直连门禁")
    controller3, _ = _controller()
    direct_denied = False
    direct_error = ""
    try:
        controller3.move_to(10, 20, intent="navigate")
    except auth.AuthorizationDeniedError as exc:
        direct_denied = True
        direct_error = str(exc)
    summary["direct_call_without_grant"] = {
        "move_to_denied": direct_denied,
        "error": direct_error,
    }

    chain_ok, chain_message = gate.verify_audit(min_entries=1)
    tampered_path = OUT / "bare_run_audit_tampered.jsonl"
    lines = audit_path.read_text(encoding="utf-8").splitlines()
    entry = json.loads(lines[1])
    entry["allowed"] = not bool(entry.get("allowed"))
    lines[1] = json.dumps(entry, ensure_ascii=False, sort_keys=True)
    tampered_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tampered_gate = auth.AuthorizationGate(tampered_path)
    tamper_ok, tamper_message = tampered_gate.verify_audit(min_entries=1)

    summary["audit"] = {
        "path": str(audit_path),
        "entries": len(lines),
        "chain_ok": chain_ok,
        "chain_message": chain_message,
        "tampered_detected": tamper_ok is False,
        "tamper_message": tamper_message,
    }
    summary["gate_state"] = gate.state()

    (OUT / "bare_run_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    auth.set_gate(None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
