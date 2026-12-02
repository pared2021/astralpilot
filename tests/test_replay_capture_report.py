"""只读采集报告进度回放测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import replay_capture_report as replay


def progress_event(attempt: int, frame: Path, **changes):
    event = {
        "attempt": attempt,
        "max_attempts": 2,
        "screen_id": "unknown",
        "known": False,
        "confidence": 0.36,
        "semantic_match": False,
        "duplicate": False,
        "duplicate_frames": 0,
        "static_frame_limit": 3,
        "target_observed": False,
        "path": str(frame.resolve()),
    }
    event.update(changes)
    return event


def capture_report(tmp_path: Path, count: int = 2):
    events = []
    attempts = []
    for attempt in range(1, count + 1):
        frame = tmp_path / f"attempt_{attempt:02d}" / "frame.png"
        frame.parent.mkdir(parents=True, exist_ok=True)
        frame.write_bytes(b"frame")
        event = progress_event(attempt, frame)
        events.append(event)
        attempts.append({"attempt": attempt, "path": event["path"]})
    return {
        "schema_version": 1,
        "mode": "read_only_target_capture",
        "attempts": attempts,
        "progress_events": events,
    }


def write_report(tmp_path: Path, report: dict) -> Path:
    path = tmp_path / "target_capture_report.json"
    path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    return path


def test_replay_emits_events_in_order_and_checks_frames(tmp_path):
    report = capture_report(tmp_path)
    emitted = []

    summary = replay.replay_report(report, emit=emitted.append)

    assert emitted == report["progress_events"]
    assert summary["event_count"] == 2
    assert summary["attempt_count"] == 2
    assert summary["sequence_valid"] is True
    assert summary["all_frames_exist"] is True
    assert summary["passed"] is True
    assert summary["input_controller_created"] is False
    assert summary["keyboard_mouse_input_sent_to_game"] is False


def test_missing_frame_fails_replay_gate(tmp_path):
    report = capture_report(tmp_path, count=1)
    missing = report["progress_events"][0]["path"]
    Path(missing).unlink()

    summary = replay.replay_report(report, emit=lambda event: None)

    assert summary["passed"] is False
    assert summary["all_frames_exist"] is False
    assert summary["missing_frames"] == [missing]


def test_non_sequential_events_are_rejected(tmp_path):
    report = capture_report(tmp_path)
    report["progress_events"][1]["attempt"] = 3

    with pytest.raises(ValueError, match="序号不连续"):
        replay.replay_report(report, emit=lambda event: None)


def test_attempt_path_mismatch_is_rejected(tmp_path):
    report = capture_report(tmp_path)
    report["attempts"][0]["path"] = str(tmp_path / "other.png")

    with pytest.raises(ValueError, match="与进度事件不一致"):
        replay.replay_report(report, emit=lambda event: None)


def test_invalid_confidence_is_rejected(tmp_path):
    report = capture_report(tmp_path, count=1)
    report["progress_events"][0]["confidence"] = 1.5

    with pytest.raises(ValueError, match="confidence"):
        replay.replay_report(report, emit=lambda event: None)


def test_report_without_progress_events_is_rejected(tmp_path):
    report = capture_report(tmp_path, count=1)
    report.pop("progress_events")
    path = write_report(tmp_path, report)

    with pytest.raises(ValueError, match="progress_events"):
        replay.load_report(path)


def test_cli_writes_summary_and_returns_success(tmp_path, capsys):
    report = capture_report(tmp_path)
    path = write_report(tmp_path, report)
    output = tmp_path / "replay.json"

    code = replay.main(["--report", str(path), "--output", str(output)])

    saved = json.loads(output.read_text(encoding="utf-8"))
    printed = capsys.readouterr().out.splitlines()
    assert code == 0
    assert saved["passed"] is True
    assert saved["event_count"] == 2
    assert [json.loads(line)["attempt"] for line in printed[:2]] == [1, 2]
    stdout_summary = json.loads("\n".join(printed[2:]))
    assert stdout_summary["source_report"] == str(path.resolve())


@pytest.mark.parametrize("delay", ["-1", "nan", "inf"])
def test_invalid_delay_is_rejected(delay):
    with pytest.raises(SystemExit):
        replay.parse_args(["--report", "unused.json", "--delay", delay])
