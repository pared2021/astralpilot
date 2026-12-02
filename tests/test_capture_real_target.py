"""有界只读目标界面捕获测试。"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from astralpilot.core.config import Config
from astralpilot.core.exceptions import GameWindowNotFoundError
from scripts import capture_real_target as target


class FakeCapture:
    backend = "printwindow"
    window = SimpleNamespace(title="崩坏：星穹铁道", class_name="UnityWndClass",
                             client_size=(1920, 1080), hwnd=123)

    def __init__(self, frames):
        self.frames = list(frames)
        self.index = 0
        self.closed = False

    def open(self):
        return None

    def grab(self):
        frame = self.frames[min(self.index, len(self.frames) - 1)]
        self.index += 1
        return frame

    def close(self):
        self.closed = True


def frame(value: int):
    return np.full((1080, 1920, 3), value, dtype=np.uint8)


def install(monkeypatch, frames, screens):
    capture = FakeCapture(frames)
    monkeypatch.setattr(target, "WindowCapture", Mock(return_value=capture))
    results = iter(screens)
    monkeypatch.setattr(target, "_perceive", lambda cfg, path: {
        "screen_id": next(results), "primary": "world", "known": True, "confidence": 0.9,
        "reason": "template and OCR agree",
        "sources": {"template": 1.0, "ocr": 0.8, "nn": 0.7},
        "candidates": [["main_menu", 0.9]],
        "state_candidates": [{
            "screen_id": "main_menu", "total": 0.9, "template": 1.0,
            "ocr": 0.8, "ocr_semantic": False, "nn": 0.7,
            "veto": False, "evidence": ["tpl:main_menu=1.0"],
        }],
        "vetoed": [],
        "nn": {"labels": {"main_menu": 0.9}, "known": True,
               "ood_score": 0.1, "model_version": "test:model"},
        "model": {"ready": True},
        "elapsed_ms": {"template": 1.0, "ocr": 2.0, "nn": 3.0},
        "ocr": [{"text": "开始探索"}],
    })
    monkeypatch.setattr(target.time, "sleep", Mock())
    return capture


def test_target_observed_saves_manifest_and_report(tmp_path, monkeypatch):
    capture = install(monkeypatch, [frame(10)], ["main_menu"])
    report, code = target.capture_target(
        tmp_path, label="main_menu", max_attempts=3, interval_seconds=0,
        cfg=Config(),
    )
    assert code == 0 and report["captured"] is True
    assert report["stop_reason"] == "target_observed"
    assert report["attempts"][0]["screen_id"] == "main_menu"
    assert report["attempts"][0]["nn"]["known"] is True
    assert report["attempts"][0]["nn"]["ood_score"] == 0.1
    assert report["attempts"][0]["sources"]["nn"] == 0.7
    assert report["attempts"][0]["state_candidates"][0]["screen_id"] == "main_menu"
    assert report["attempts"][0]["vetoed"] == []
    assert report["attempts"][0]["model"]["ready"] is True
    assert [event["attempt"] for event in report["progress_events"]] == [1]
    assert report["progress_events"][0]["path"] == report["attempts"][0]["path"]
    assert report["reuse_engine"] is False
    assert report["game_window_connected"] is True
    assert report["input_controller_created"] is False
    assert report["keyboard_mouse_input_sent"] is False
    manifest = json.loads((tmp_path / "corpus" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["frames"][0]["label"] == "main_menu"
    assert manifest["frames"][0]["source_kind"] == "window_capture"
    assert capture.closed is True


def test_unknown_target_label_is_not_saved(tmp_path, monkeypatch):
    capture = install(monkeypatch, [frame(15), frame(15)], ["main_menu", "main_menu"])
    monkeypatch.setattr(target, "_perceive", lambda cfg, path: {
        "screen_id": "main_menu", "primary": "main_menu", "known": False, "confidence": 0.3645,
    })
    report, code = target.capture_target(
        tmp_path, label="main_menu", max_attempts=3, interval_seconds=0,
        static_frame_limit=1, cfg=Config(),
    )
    assert code == 1 and report["captured"] is False
    assert report["stop_reason"] == "static_frame"
    assert not (tmp_path / "corpus").exists()
    assert capture.closed is True


def test_low_confidence_target_label_is_not_saved(tmp_path, monkeypatch):
    capture = install(monkeypatch, [frame(16), frame(16)], ["main_menu", "main_menu"])
    monkeypatch.setattr(target, "_perceive", lambda cfg, path: {
        "screen_id": "main_menu", "primary": "main_menu", "known": True, "confidence": 0.2,
    })
    report, code = target.capture_target(
        tmp_path, label="main_menu", max_attempts=3, interval_seconds=0,
        min_confidence=0.45, cfg=Config(),
    )
    assert code == 1 and report["captured"] is False
    assert not (tmp_path / "corpus").exists()
    assert capture.closed is True


def test_high_confidence_without_semantic_keywords_is_not_saved(tmp_path, monkeypatch):
    capture = install(monkeypatch, [frame(17), frame(17)], ["main_menu", "main_menu"])
    monkeypatch.setattr(target, "_perceive", lambda cfg, path: {
        "screen_id": "main_menu", "primary": "main_menu", "known": True, "confidence": 0.99,
        "ocr": [{"text": "背包"}, {"text": "光锥"}, {"text": "强化"}],
    })
    report, code = target.capture_target(
        tmp_path, label="main_menu", max_attempts=3, interval_seconds=0,
        cfg=Config(),
    )
    assert code == 1 and report["captured"] is False
    assert report["attempts"][0]["semantic_match"] is False
    assert report["attempts"][0]["matched_keywords"] == []
    assert not (tmp_path / "corpus").exists()
    assert capture.closed is True


def test_multi_target_capture_saves_matching_second_label(tmp_path, monkeypatch):
    capture = FakeCapture([frame(18)])
    monkeypatch.setattr(target, "WindowCapture", Mock(return_value=capture))
    monkeypatch.setattr(target, "_perceive", lambda cfg, path: {
        "screen_id": "mail", "primary": "mail", "known": True, "confidence": 0.93,
        "ocr": [{"text": "邮件"}, {"text": "一键领取"}],
    })
    monkeypatch.setattr(target.time, "sleep", Mock())

    report, code = target.capture_target(
        tmp_path, label=["daily_training", "mail"], max_attempts=2,
        interval_seconds=0, cfg=Config(),
    )

    assert code == 0 and report["captured"] is True
    assert report["target_labels"] == ["daily_training", "mail"]
    assert report["attempts"][0]["matched_target"] == "mail"
    assert report["attempts"][0]["semantic_matches"]["mail"] is True
    manifest = json.loads((tmp_path / "corpus" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["frames"][0]["label"] == "mail"
    assert capture.closed is True


def test_multi_target_does_not_use_other_label_keywords(tmp_path, monkeypatch):
    capture = FakeCapture([frame(19), frame(19)])
    monkeypatch.setattr(target, "WindowCapture", Mock(return_value=capture))
    monkeypatch.setattr(target, "_perceive", lambda cfg, path: {
        "screen_id": "mail", "primary": "mail", "known": True, "confidence": 0.99,
        "ocr": [{"text": "每日实训"}],
    })
    monkeypatch.setattr(target.time, "sleep", Mock())

    report, code = target.capture_target(
        tmp_path, label=["daily_training", "mail"], max_attempts=3,
        interval_seconds=0, cfg=Config(),
    )

    assert code == 1 and report["captured"] is False
    assert report["attempts"][0]["matched_target"] == ""
    assert report["attempts"][0]["semantic_match"] is False
    assert not (tmp_path / "corpus").exists()
    assert capture.closed is True


def test_label_normalization_rejects_empty_and_invalid_values():
    assert target._normalize_labels("mail") == ("mail",)
    assert target._normalize_labels(["mail", "mail", "daily_training"]) == (
        "mail", "daily_training",
    )
    with pytest.raises(ValueError, match="至少需要一个"):
        target._normalize_labels([])
    with pytest.raises(ValueError, match="只能包含"):
        target._normalize_labels(["bad label"])


def test_semantic_gate_uses_ocr_keyword_groups():
    matched, texts, keywords = target._semantic_match(
        "main_menu", [{"text": "手机"}, {"text": "地图"}],
    )
    assert matched is True and keywords == ["手机+地图"]
    matched, texts, keywords = target._semantic_match(
        "main_menu", [{"text": "背包"}, {"text": "光锥"}],
    )
    assert matched is False and keywords == []
    matched, texts, keywords = target._semantic_match(
        "main_menu", [{"text": "其他"}], ["其他"],
    )
    assert matched is True and keywords == ["其他"]


@pytest.mark.parametrize(("label", "ocr", "keywords"), [
    ("daily_reward", [{"text": "实训奖励"}, {"text": "确认"}], ["实训奖励+确认"]),
    ("mail", [{"text": "邮件"}, {"text": "一键领取"}], ["邮件+一键领取"]),
    ("sign_in", [{"text": "每日签到"}], ["每日签到"]),
])
def test_new_readonly_targets_capture_with_semantic_evidence(
    tmp_path, monkeypatch, label, ocr, keywords,
):
    capture = FakeCapture([frame(30)])
    monkeypatch.setattr(target, "WindowCapture", Mock(return_value=capture))
    monkeypatch.setattr(target, "_perceive", lambda cfg, path: {
        "screen_id": label,
        "primary": label,
        "known": True,
        "confidence": 0.92,
        "ocr": ocr,
    })

    report, code = target.capture_target(
        tmp_path, label=label, max_attempts=2, interval_seconds=0, cfg=Config(),
    )

    assert code == 0 and report["captured"] is True
    assert report["attempts"][0]["matched_target"] == label
    assert report["attempts"][0]["matched_keywords"] == keywords
    manifest = json.loads((tmp_path / "corpus" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["frames"][0]["label"] == label
    assert manifest["frames"][0]["source_kind"] == "window_capture"
    assert report["input_controller_created"] is False
    assert report["keyboard_mouse_input_sent"] is False
    assert capture.closed is True


@pytest.mark.parametrize("limit,expected_attempts", [(1, 2), (3, 4)])
def test_static_frame_stops_after_configured_duplicates(
    tmp_path, monkeypatch, limit, expected_attempts,
):
    capture = install(monkeypatch, [frame(20)], ["world"] * expected_attempts)
    report, code = target.capture_target(
        tmp_path, label="main_menu", max_attempts=5, interval_seconds=0,
        static_frame_limit=limit, cfg=Config(),
    )
    assert code == 1 and report["captured"] is False
    assert report["stop_reason"] == "static_frame"
    assert report["static_frame_limit"] == limit
    assert report["duplicate_frames"] == limit
    assert len(report["attempts"]) == expected_attempts
    assert [item["duplicate"] for item in report["attempts"]] == [
        False, *([True] * limit)
    ]
    assert not (tmp_path / "corpus").exists()
    target.time.sleep.assert_not_called()
    assert capture.closed is True


def test_late_target_after_static_frames_is_captured(tmp_path, monkeypatch):
    capture = install(
        monkeypatch,
        [frame(20), frame(20), frame(20), frame(21)],
        ["world", "world", "world", "main_menu"],
    )
    report, code = target.capture_target(
        tmp_path, label="main_menu", max_attempts=5, interval_seconds=0,
        static_frame_limit=3, cfg=Config(),
    )

    assert code == 0 and report["captured"] is True
    assert report["stop_reason"] == "target_observed"
    assert len(report["attempts"]) == 4
    assert report["duplicate_frames"] == 0
    assert report["capture"]["label"] == "main_menu"
    assert (tmp_path / "corpus" / "manifest.json").is_file()
    assert capture.closed is True


def test_capture_progress_callback_reports_each_attempt(tmp_path, monkeypatch):
    install(
        monkeypatch,
        [frame(20), frame(20), frame(20), frame(21)],
        ["world", "world", "world", "main_menu"],
    )
    events = []

    report, code = target.capture_target(
        tmp_path, label="main_menu", max_attempts=5, interval_seconds=0,
        static_frame_limit=3, cfg=Config(), progress_callback=events.append,
    )

    assert code == 0 and report["captured"] is True
    assert [item["attempt"] for item in events] == [1, 2, 3, 4]
    assert [item["duplicate_frames"] for item in events] == [0, 1, 2, 0]
    assert [item["screen_id"] for item in events] == [
        "world", "world", "world", "main_menu",
    ]
    assert events[-1]["target_observed"] is True
    assert all(item["max_attempts"] == 5 for item in events)
    assert all(Path(item["path"]).is_file() for item in events)
    assert report["progress_events"] == events
    saved = json.loads(
        (tmp_path / "target_capture_report.json").read_text(encoding="utf-8")
    )
    assert saved["progress_events"] == events


def test_progress_event_is_persisted_before_callback(tmp_path, monkeypatch):
    capture = install(monkeypatch, [frame(21), frame(21)], ["world", "world"])
    observed: list[list[dict]] = []

    def inspect_persisted(event):
        saved = json.loads(
            (tmp_path / "target_capture_report.json").read_text(encoding="utf-8")
        )
        assert saved["progress_events"][-1] == event
        observed.append(saved["progress_events"])

    report, code = target.capture_target(
        tmp_path, label="main_menu", max_attempts=2, interval_seconds=0,
        static_frame_limit=3, cfg=Config(), progress_callback=inspect_persisted,
    )

    assert code == 1 and report["stop_reason"] == "attempt_limit"
    assert [len(events) for events in observed] == [1, 2]
    assert observed[-1] == report["progress_events"]
    assert capture.closed is True


def test_capture_target_reuses_perception_state(tmp_path, monkeypatch):
    capture = FakeCapture([frame(20), frame(21)])
    monkeypatch.setattr(target, "WindowCapture", Mock(return_value=capture))
    shared_states = []

    def perceive(cfg, path, shared_state=None):
        shared_states.append(shared_state)
        return {
            "screen_id": "world", "primary": "world", "known": False,
            "confidence": 0.3,
        }

    monkeypatch.setattr(target, "_perceive", perceive)

    report, code = target.capture_target(
        tmp_path, label="main_menu", max_attempts=2, interval_seconds=0,
        cfg=Config(), reuse_engine=True,
    )

    assert code == 1 and report["stop_reason"] == "attempt_limit"
    assert report["reuse_engine"] is True
    assert len(shared_states) == 2
    assert shared_states[0] is shared_states[1]
    assert shared_states[0] == {}
    assert capture.closed is True


def test_attempt_limit_is_bounded(tmp_path, monkeypatch):
    capture = install(monkeypatch, [frame(30), frame(31), frame(32)], ["world"] * 3)
    report, code = target.capture_target(
        tmp_path, label="login", max_attempts=3, interval_seconds=0,
        cfg=Config(),
    )
    assert code == 1 and report["captured"] is False
    assert report["stop_reason"] == "attempt_limit"
    assert len(report["attempts"]) == 3
    target.time.sleep.assert_not_called()
    assert capture.closed is True


def test_missing_game_window_is_reported_with_next_action(tmp_path, monkeypatch):
    class MissingWindowCapture:
        def __init__(self):
            self.closed = False

        def open(self):
            raise GameWindowNotFoundError("未找到游戏窗口")

        def close(self):
            self.closed = True

    capture = MissingWindowCapture()
    monkeypatch.setattr(target, "WindowCapture", Mock(return_value=capture))

    report, code = target.capture_target(
        tmp_path, label="guide_page", max_attempts=3, interval_seconds=0,
        cfg=Config(),
    )

    assert code == 1 and report["captured"] is False
    assert report["game_window_connected"] is False
    assert report["stop_reason"] == "window_not_found"
    assert report["error_type"] == "GameWindowNotFoundError"
    assert "请先启动" in report["next_action"]
    assert report["attempts"] == []
    assert not (tmp_path / "corpus").exists()
    assert capture.closed is True


def test_perception_failure_is_reported_without_corpus(tmp_path, monkeypatch):
    capture = install(monkeypatch, [frame(40)], [])
    monkeypatch.setattr(target, "_perceive", Mock(side_effect=RuntimeError("perception failed")))
    report, code = target.capture_target(
        tmp_path, label="login", max_attempts=2, interval_seconds=0,
        cfg=Config(),
    )
    assert code == 1 and report["captured"] is False
    assert report["game_window_connected"] is True
    assert report["stop_reason"] == "error"
    assert report["error_type"] == "RuntimeError"
    assert report["error"] == "perception failed"
    assert not (tmp_path / "corpus").exists()
    assert capture.closed is True


@pytest.mark.parametrize("attempts,interval", [(0, 0), (1, -1)])
def test_invalid_limits_are_rejected(tmp_path, attempts, interval):
    with pytest.raises(ValueError):
        target.capture_target(
            tmp_path, label="login", max_attempts=attempts,
            interval_seconds=interval, cfg=Config(),
        )


def test_static_frame_limit_must_be_positive(tmp_path):
    with pytest.raises(ValueError, match="static_frame_limit"):
        target.capture_target(
            tmp_path, label="login", static_frame_limit=0, cfg=Config(),
        )


def test_cli_passes_static_frame_limit(tmp_path, monkeypatch, capsys):
    runner = Mock(return_value=({"captured": False, "stop_reason": "attempt_limit"}, 1))
    monkeypatch.setattr(target, "capture_target", runner)

    code = target.main([
        "--label", "main_menu",
        "--out-dir", str(tmp_path),
        "--static-frame-limit", "5",
        "--reuse-engine",
    ])

    assert code == 1
    assert runner.call_args.kwargs["static_frame_limit"] == 5
    assert runner.call_args.kwargs["reuse_engine"] is True
    assert "attempt_limit" in capsys.readouterr().out


def test_pre_cancelled_capture_does_not_attempt_or_publish(tmp_path, monkeypatch):
    capture = install(monkeypatch, [frame(50)], ["world"])
    stop_event = threading.Event()
    stop_event.set()

    report, code = target.capture_target(
        tmp_path, label="mail", max_attempts=3, interval_seconds=0,
        cfg=Config(), stop_event=stop_event,
    )

    assert code == 1
    assert report["cancelled"] is True
    assert report["stop_reason"] == "cancelled"
    assert report["attempts"] == []
    assert not (tmp_path / "corpus").exists()
    assert capture.closed is True


def test_cancel_during_wait_stops_after_one_attempt(tmp_path, monkeypatch):
    capture = install(monkeypatch, [frame(51), frame(52)], ["world", "world"])

    class CancelOnWait:
        def is_set(self):
            return False

        def wait(self, timeout):
            return True

    report, code = target.capture_target(
        tmp_path, label="mail", max_attempts=3, interval_seconds=1.0,
        cfg=Config(), stop_event=CancelOnWait(),
    )

    assert code == 1
    assert report["cancelled"] is True
    assert report["stop_reason"] == "cancelled"
    assert len(report["attempts"]) == 1
    assert not (tmp_path / "corpus").exists()
    assert capture.closed is True
