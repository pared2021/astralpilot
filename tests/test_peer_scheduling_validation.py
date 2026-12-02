"""失败调度 clean-room 对照实验的回归测试。"""

from __future__ import annotations

import pytest

from scripts.validate_peer_scheduling import build_report, run_schedule


def test_loop_failure_waits_then_continues() -> None:
    waits: list[int] = []

    def wait() -> None:
        waits.append(1)

    result = run_schedule([True, False, True], loop_mode=True, wait=wait)

    assert result == {
        "cycles_completed": 3,
        "wait_calls": 1,
        "process_exits": 0,
        "exit_code": 0,
        "error": "",
    }
    assert waits == [1]


def test_single_run_preserves_failure_exit() -> None:
    result = run_schedule([True, False, True], loop_mode=False, wait=lambda: None)

    assert result["cycles_completed"] == 2
    assert result["exit_code"] == 1
    assert result["wait_calls"] == 0


def test_wait_failure_exits_fail_closed() -> None:
    def wait() -> None:
        raise RuntimeError("clock unavailable")

    result = run_schedule([False], loop_mode=True, wait=wait)

    assert result["exit_code"] == 2
    assert result["process_exits"] == 1
    assert "clock unavailable" in result["error"]


def test_report_requires_measured_baseline_improvement() -> None:
    report = build_report()

    assert report["passed"] is True
    assert report["baseline"]["result"]["process_exits"] == 1
    assert report["adapted"]["result"]["process_exits"] == 0
    assert report["input"]["type"] == "fixture"


@pytest.mark.parametrize("outcomes", [[], [True], [False], [True, False, False, True]])
def test_schedule_handles_bounded_outcome_sequences(outcomes: list[bool]) -> None:
    result = run_schedule(outcomes, loop_mode=True, wait=lambda: None)

    assert result["cycles_completed"] == len(outcomes)
    assert result["wait_calls"] == outcomes.count(False)
    assert result["exit_code"] == 0
