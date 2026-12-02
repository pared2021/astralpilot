"""GUI 实时采集进度验证脚本参数测试。"""

from __future__ import annotations

import pytest

from scripts import verify_gui_capture_progress as verifier


def test_arguments_accept_capture_progress_settings(tmp_path):
    args = verifier.parse_args([
        "--out-dir", str(tmp_path),
        "--label", "mail",
        "--max-attempts", "5",
        "--interval-seconds", "0.5",
    ])

    assert args.out_dir == str(tmp_path)
    assert args.label == "mail"
    assert args.max_attempts == 5
    assert args.interval_seconds == 0.5


@pytest.mark.parametrize("arguments", [
    ["--max-attempts", "0"],
    ["--interval-seconds", "-1"],
])
def test_invalid_capture_limits_are_rejected(arguments):
    with pytest.raises(SystemExit):
        verifier.parse_args(arguments)
