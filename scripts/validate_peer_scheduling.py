"""验证同类项目失败调度修复的 clean-room 对照实验。"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402


def run_schedule(
    outcomes: list[bool],
    *,
    loop_mode: bool,
    wait: Callable[[], None],
) -> dict[str, Any]:
    completed = 0
    wait_calls = 0
    exit_code = 0
    error = ""
    for succeeded in outcomes:
        completed += 1
        if succeeded:
            continue
        if not loop_mode:
            exit_code = 1
            break
        try:
            wait()
        except Exception as exc:  # noqa: BLE001
            exit_code = 2
            error = f"{type(exc).__name__}: {exc}"
            break
        wait_calls += 1
    return {
        "cycles_completed": completed,
        "wait_calls": wait_calls,
        "process_exits": int(exit_code != 0),
        "exit_code": exit_code,
        "error": error,
    }


def _no_wait() -> None:
    return None


def _failed_wait() -> None:
    raise RuntimeError("wait failed")


def build_report() -> dict[str, Any]:
    outcomes = [True, False, True]
    input_bytes = json.dumps(outcomes, separators=(",", ":")).encode("utf-8")
    naive = run_schedule(outcomes, loop_mode=False, wait=_no_wait)
    adapted = run_schedule(outcomes, loop_mode=True, wait=_no_wait)
    single_run = run_schedule([True, False], loop_mode=False, wait=_no_wait)
    wait_failure = run_schedule([False], loop_mode=True, wait=_failed_wait)
    return {
        "schema_version": 1,
        "mode": "peer_scheduling_cleanroom_validation",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": "clean-room adaptation inspired by moesnow/March7thAssistant issue #1366 and commit 9026d76b6b672ffce939a196ef09c2b5e7dde368",
        "input": {
            "outcomes": outcomes,
            "sha256": hashlib.sha256(input_bytes).hexdigest(),
            "type": "fixture",
        },
        "baseline": {"strategy": "failure exits process", "result": naive},
        "adapted": {"strategy": "loop mode waits after failure then continues", "result": adapted},
        "negative_controls": {
            "single_run_preserves_failure_exit": single_run,
            "wait_failure_exits_fail_closed": wait_failure,
        },
        "passed": (
            naive["process_exits"] == 1
            and naive["cycles_completed"] == 2
            and adapted["process_exits"] == 0
            and adapted["cycles_completed"] == 3
            and adapted["wait_calls"] == 1
            and single_run["exit_code"] == 1
            and wait_failure["exit_code"] == 2
        ),
        "limitations": "只验证调度状态机，不证明真实游戏任务、GUI 或生产入口已集成。",
        "safety": {
            "game_window_connected": False,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
            "model_trained": False,
        },
    }


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="运行失败调度 clean-room 对照实验")
    parser.add_argument(
        "--out",
        default=str(ROOT / "data/reports/iteration203_peer_evolution/local_validation/scheduling.json"),
    )
    args = parser.parse_args(argv)
    started = time.perf_counter()
    report = build_report()
    report["wall_ms"] = round((time.perf_counter() - started) * 1000, 3)
    output = Path(args.out).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(output)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
