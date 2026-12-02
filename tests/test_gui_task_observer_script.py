"""GUI 任务观察验证脚本参数测试。"""

from __future__ import annotations

import pytest

from scripts import verify_gui_task_observer as verifier


def test_default_arguments_keep_single_frame_behavior():
    args = verifier.parse_args([])

    assert args.task == "daily"
    assert args.max_attempts == 1
    assert args.interval_seconds == 0.0


def test_custom_arguments_support_multi_frame_observation():
    args = verifier.parse_args([
        "--out-dir", "data/reports/custom",
        "--task", "chest",
        "--max-attempts", "3",
        "--interval-seconds", "1.5",
    ])

    assert args.out_dir == "data/reports/custom"
    assert args.task == "chest"
    assert args.max_attempts == 3
    assert args.interval_seconds == 1.5


def test_timeline_summary_counts_events_and_preserves_empty_default():
    timeline = [
        {"attempt": 1, "kind": "screen_observed"},
        {"attempt": 2, "kind": "screen_changed"},
        {"attempt": 3, "kind": "screen_changed"},
    ]

    assert verifier.summarize_timeline({"timeline": timeline}) == (
        timeline,
        {"screen_changed": 2, "screen_observed": 1},
    )
    assert verifier.summarize_timeline({}) == ([], {})


@pytest.mark.parametrize("arguments", [
    ["--max-attempts", "0"],
    ["--interval-seconds", "-1"],
])
def test_invalid_limits_are_rejected(arguments):
    with pytest.raises(SystemExit):
        verifier.parse_args(arguments)
