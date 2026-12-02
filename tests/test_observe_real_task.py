"""有界只读任务观察器测试。"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from astralpilot.core.config import Config
from astralpilot.perception.task_menu import CATEGORIES
from scripts import observe_real_task as observer


def snapshot(
    *,
    screen_id: str = "main_menu",
    progress: dict | None = None,
    done: set[str] | None = None,
    complete: bool = False,
) -> dict:
    names = ["回到主界面", "打开邮件", "领取邮件"]
    return {
        "task_id": "daily",
        "screen_id": screen_id,
        "known": True,
        "progress": progress or {},
        "complete": complete,
        "subgoals": [
            {
                "index": index,
                "name": name,
                "screen_id": "main_menu" if index == 0 else ("mail" if index == 1 else None),
                "done": name in (done or set()),
                "optional": False,
                "needs_ocr": index == 2,
            }
            for index, name in enumerate(names)
        ],
        "required_completed": len(done or set()),
        "required_total": 3,
    }


def story_snapshot(
    *,
    screen_id: str = "world",
    done: set[str] | None = None,
    complete: bool = False,
) -> dict:
    names = ["回到大世界", "推进第1章", "推进第2章", "主线收尾"]
    return {
        "task_id": "main_story",
        "screen_id": screen_id,
        "known": True,
        "progress": {},
        "complete": complete,
        "subgoals": [
            {
                "index": index,
                "name": name,
                "screen_id": "world" if index == 0 else None,
                "done": name in (done or set()),
                "optional": index == 3,
                "needs_ocr": False,
            }
            for index, name in enumerate(names)
        ],
        "required_completed": len(done or set()),
        "required_total": 3,
    }


def result(snap: dict) -> dict:
    return {
        "screen_id": snap["screen_id"],
        "known": snap["known"],
        "confidence": 0.95,
        "nn": {"known": True, "ood_score": 0.1, "model_version": "test"},
        "task_snapshot": snap,
        "wall_ms": 1.0,
    }


def make_frames(root: Path, count: int) -> list[Path]:
    paths = []
    for index in range(count):
        path = root / f"{index + 1:02d}.png"
        path.write_bytes(f"frame-{index}".encode("ascii"))
        paths.append(path)
    return paths


def test_merge_snapshot_accumulates_progress_and_done_monotonically():
    aggregate = observer._empty_aggregate("daily")
    observer._merge_snapshot(
        aggregate,
        snapshot(progress={"daily_points": 200, "mail_claimed": True}, done={"回到主界面"}),
    )
    observer._merge_snapshot(
        aggregate,
        snapshot(
            screen_id="mail",
            progress={"daily_points": 100, "mail_claimed": False},
            done={"打开邮件"},
        ),
    )

    assert aggregate["progress"]["daily_points"] == 200
    assert aggregate["progress"]["mail_claimed"] is True
    assert aggregate["subgoals"][0]["done"] is True
    assert aggregate["subgoals"][1]["done"] is True
    assert aggregate["required_completed"] == 2


def test_fixture_observer_stops_when_task_completes(tmp_path):
    frames = make_frames(tmp_path, 3)
    calls = iter([
        result(snapshot(done={"回到主界面"})),
        result(snapshot(screen_id="mail", progress={"mail_claimed": True},
                        done={"回到主界面", "打开邮件", "领取邮件"}, complete=True)),
    ])

    report, code = observer.observe_fixture_frames(
        frames,
        tmp_path / "out",
        Config(),
        perceiver=lambda cfg, path, task_id: next(calls),
    )

    assert code == 0
    assert report["stop_reason"] == "completed"
    assert len(report["frames"]) == 2
    assert report["aggregate"]["complete"] is True
    assert report["aggregate"]["progress"]["mail_claimed"] is True
    assert report["input_controller_created"] is False
    assert report["keyboard_mouse_input_sent"] is False
    assert (tmp_path / "out" / "task_observation_report.json").is_file()


def test_fixture_observer_respects_attempt_limit(tmp_path):
    frames = make_frames(tmp_path, 3)

    report, code = observer.observe_fixture_frames(
        frames,
        tmp_path / "out",
        Config(),
        max_attempts=2,
        perceiver=lambda cfg, path, task_id: result(snapshot()),
    )

    assert code == 1
    assert report["stop_reason"] == "attempt_limit"
    assert len(report["frames"]) == 2
    assert report["complete"] is False
    assert report["reuse_engine"] is False


def test_fixture_observer_reuses_worker_components(tmp_path, monkeypatch):
    frames = make_frames(tmp_path, 2)
    shared_states = []

    class FakeSignal:
        def __init__(self):
            self.callbacks = []

        def connect(self, callback):
            self.callbacks.append(callback)

        def emit(self, value):
            for callback in self.callbacks:
                callback(value)

    class FakeWorker:
        def __init__(self, cfg, image_path, task_id, parent=None, *, shared_state=None):
            self.done = FakeSignal()
            self.failed = FakeSignal()
            self.shared_state = shared_state
            shared_states.append(shared_state)

        def run(self):
            self.done.emit(result(snapshot()))

    monkeypatch.setattr(observer, "OfflinePerceptionWorker", FakeWorker)

    report, code = observer.observe_fixture_frames(
        frames,
        tmp_path / "out",
        Config(),
        reuse_engine=True,
    )

    assert code == 1
    assert report["reuse_engine"] is True
    assert len(shared_states) == 2
    assert shared_states[0] is shared_states[1]
    assert shared_states[0] == {}


def test_light_cone_detail_suggestion_is_read_only():
    suggestion = observer._task_suggestion(result(snapshot(screen_id="light_cone_detail")))

    assert suggestion == {
        "kind": "return_to_task",
        "message": "当前为光锥详情，请手动返回手机或背包后继续任务。",
        "input_sent": False,
    }


def test_main_menu_suggests_next_manual_step():
    suggestion = observer._task_suggestion(result(snapshot(done={"回到主界面"})))

    assert suggestion == {
        "kind": "open_mail",
        "message": "请手动打开邮件界面后继续观察。",
        "input_sent": False,
    }


@pytest.mark.parametrize(("name", "kind"), [
    ("回到主界面", "return_to_main_menu"),
    ("打开签到", "open_sign_in"),
    ("完成签到", "complete_sign_in"),
    ("打开邮件", "open_mail"),
    ("领取邮件", "claim_mail"),
    ("打开派遣", "open_assignment"),
    ("派遣领取与重派", "complete_assignment"),
    ("打开每日实训", "open_daily_training"),
    ("完成实训条目", "complete_training"),
    ("领取实训奖励", "claim_training_reward"),
])
def test_daily_subgoal_suggestions_are_read_only(name, kind):
    aggregate = {
        "task_id": "daily",
        "complete": False,
        "subgoals": [{"name": name, "done": False, "optional": False}],
    }

    suggestion = observer._task_suggestion(result(snapshot()), aggregate)

    assert suggestion["kind"] == kind
    assert suggestion["message"]
    assert suggestion["input_sent"] is False


@pytest.mark.parametrize(("name", "kind", "message"), [
    ("回到大世界", "enter_world", "请手动进入大世界后继续观察。"),
    ("推进第1章", "advance_story_chapter", "请手动推进第1章后继续观察。"),
    ("推进第12章", "advance_story_chapter", "请手动推进第12章后继续观察。"),
])
def test_main_story_subgoal_suggestions_are_read_only(name, kind, message):
    aggregate = {
        "task_id": "main_story",
        "complete": False,
        "subgoals": [{"name": name, "done": False, "optional": False}],
    }

    suggestion = observer._task_suggestion(result(story_snapshot()), aggregate)

    assert suggestion == {
        "kind": kind,
        "message": message,
        "input_sent": False,
    }


def test_main_story_suggestion_skips_completed_world_and_optional_finish():
    aggregate = {
        "task_id": "main_story",
        "complete": False,
        "subgoals": [
            {"name": "回到大世界", "done": True, "optional": False},
            {"name": "推进第1章", "done": False, "optional": False},
            {"name": "主线收尾", "done": False, "optional": True},
        ],
    }

    suggestion = observer._task_suggestion(result(story_snapshot()), aggregate)

    assert suggestion["kind"] == "advance_story_chapter"
    assert "第1章" in suggestion["message"]


def test_main_story_required_done_has_no_suggestion():
    aggregate = {
        "task_id": "main_story",
        "complete": False,
        "subgoals": [
            {"name": "回到大世界", "done": True, "optional": False},
            {"name": "推进第1章", "done": True, "optional": False},
            {"name": "主线收尾", "done": False, "optional": True},
        ],
    }

    assert observer._task_suggestion(result(story_snapshot()), aggregate) is None


def test_main_story_suggestions_follow_aggregate_progress(tmp_path):
    frames = make_frames(tmp_path, 2)
    calls = iter([
        result(story_snapshot(screen_id="map")),
        result(story_snapshot(screen_id="world", done={"回到大世界"})),
    ])

    report, code = observer.observe_fixture_frames(
        frames,
        tmp_path / "out",
        Config(),
        task_id="main_story",
        perceiver=lambda cfg, path, task_id: next(calls),
    )

    assert code == 1
    assert [frame["suggestion"]["kind"] for frame in report["frames"]] == [
        "enter_world", "advance_story_chapter",
    ]
    events = [
        item for item in report["timeline"]
        if item["kind"].startswith("suggestion_")
    ]
    assert [item["kind"] for item in events] == [
        "suggestion_raised", "suggestion_changed",
    ]


def test_suggestion_uses_first_incomplete_required_subgoal():
    aggregate = {
        "task_id": "daily",
        "complete": False,
        "subgoals": [
            {"name": "回到主界面", "done": True, "optional": False},
            {"name": "打开签到", "done": False, "optional": False},
            {"name": "完成签到", "done": False, "optional": False},
            {"name": "收尾回主界面", "done": False, "optional": True},
        ],
    }

    suggestion = observer._task_suggestion(result(snapshot()), aggregate)

    assert suggestion["kind"] == "open_sign_in"


def test_completed_or_unsupported_task_has_no_suggestion():
    complete = {
        "task_id": "daily",
        "complete": True,
        "subgoals": [{"name": "领取邮件", "done": False, "optional": False}],
    }
    other_task = {
        "task_id": "chest",
        "complete": False,
        "subgoals": [{"name": "领取邮件", "done": False, "optional": False}],
    }

    assert observer._task_suggestion(result(snapshot()), complete) is None
    assert observer._task_suggestion(result(snapshot()), other_task) is None


def test_unknown_light_cone_frame_has_no_suggestion():
    unknown = result(snapshot(screen_id="light_cone_detail"))
    unknown["known"] = False
    assert observer._task_suggestion(unknown) is None


def test_fixture_observer_persists_light_cone_suggestion(tmp_path):
    frames = make_frames(tmp_path, 1)

    report, code = observer.observe_fixture_frames(
        frames,
        tmp_path / "out",
        Config(),
        perceiver=lambda cfg, path, task_id: result(
            snapshot(screen_id="light_cone_detail")
        ),
    )

    assert code == 1
    assert report["frames"][0]["suggestion"]["kind"] == "return_to_task"
    assert report["frames"][0]["diagnostics"]["suggestion"] == (
        report["frames"][0]["suggestion"]
    )


def test_timeline_records_suggestion_raised_and_cleared_once(tmp_path):
    frames = make_frames(tmp_path, 3)
    calls = iter([
        result(snapshot(screen_id="light_cone_detail")),
        result(snapshot(screen_id="light_cone_detail")),
        result({**snapshot(screen_id="world"), "known": False}),
    ])

    report, code = observer.observe_fixture_frames(
        frames,
        tmp_path / "out",
        Config(),
        perceiver=lambda cfg, path, task_id: next(calls),
    )

    suggestion_events = [
        item for item in report["timeline"]
        if item["kind"].startswith("suggestion_")
    ]
    assert code == 1
    assert [item["kind"] for item in suggestion_events] == [
        "suggestion_raised", "suggestion_cleared",
    ]
    assert [item["attempt"] for item in suggestion_events] == [1, 3]
    assert suggestion_events[0]["to_kind"] == "return_to_task"
    assert suggestion_events[0]["input_sent"] is False
    assert "光锥详情" in suggestion_events[0]["message"]


def test_suggestions_follow_monotonic_aggregate_progress(tmp_path):
    frames = make_frames(tmp_path, 2)
    calls = iter([
        result(snapshot(done={"回到主界面"})),
        result(snapshot(screen_id="mail", done={"回到主界面", "打开邮件"})),
    ])

    report, code = observer.observe_fixture_frames(
        frames,
        tmp_path / "out",
        Config(),
        perceiver=lambda cfg, path, task_id: next(calls),
    )

    assert code == 1
    assert [frame["suggestion"]["kind"] for frame in report["frames"]] == [
        "open_mail", "claim_mail",
    ]
    suggestion_events = [
        item for item in report["timeline"]
        if item["kind"].startswith("suggestion_")
    ]
    assert [item["kind"] for item in suggestion_events] == [
        "suggestion_raised", "suggestion_changed",
    ]
    assert all(frame["suggestion"]["input_sent"] is False for frame in report["frames"])


def test_unknown_frames_have_no_suggestion_events(tmp_path):
    frames = make_frames(tmp_path, 2)
    unknown = snapshot(screen_id="world")
    unknown["known"] = False

    report, code = observer.observe_fixture_frames(
        frames,
        tmp_path / "out",
        Config(),
        perceiver=lambda cfg, path, task_id: result(unknown),
    )

    assert code == 1
    assert not any(
        item["kind"].startswith("suggestion_") for item in report["timeline"]
    )


def test_pre_cancelled_observer_writes_report_without_frames(tmp_path):
    frames = make_frames(tmp_path, 2)
    stop_event = threading.Event()
    stop_event.set()

    report, code = observer.observe_fixture_frames(
        frames,
        tmp_path / "out",
        Config(),
        stop_event=stop_event,
        perceiver=lambda cfg, path, task_id: result(snapshot()),
    )

    assert code == 1
    assert report["stop_reason"] == "cancelled"
    assert report["frames"] == []
    assert (tmp_path / "out" / "task_observation_report.json").is_file()


def test_cancel_during_wait_stops_after_one_frame(tmp_path):
    frames = make_frames(tmp_path, 2)

    class CancelOnWait:
        def is_set(self):
            return False

        def wait(self, timeout):
            return True

    report, code = observer.observe_fixture_frames(
        frames,
        tmp_path / "out",
        Config(),
        interval_seconds=1.0,
        stop_event=CancelOnWait(),
        perceiver=lambda cfg, path, task_id: result(snapshot()),
    )

    assert code == 1
    assert report["stop_reason"] == "cancelled"
    assert len(report["frames"]) == 1


def test_missing_snapshot_is_reported_as_error(tmp_path):
    frames = make_frames(tmp_path, 1)

    report, code = observer.observe_fixture_frames(
        frames,
        tmp_path / "out",
        Config(),
        perceiver=lambda cfg, path, task_id: {"screen_id": "main_menu"},
    )

    assert code == 1
    assert report["stop_reason"] == "error"
    assert report["error_type"] == "RuntimeError"
    assert "task_snapshot" in report["error"]


def test_timeline_records_screen_progress_and_subgoal_changes(tmp_path):
    frames = make_frames(tmp_path, 2)
    calls = iter([
        result(snapshot(progress={"daily_points": 200}, done={"回到主界面"})),
        result(snapshot(
            screen_id="mail",
            progress={"daily_points": 100},
            done={"回到主界面", "打开邮件"},
        )),
    ])

    report, code = observer.observe_fixture_frames(
        frames,
        tmp_path / "out",
        Config(),
        perceiver=lambda cfg, path, task_id: next(calls),
    )

    assert code == 1
    assert [item["kind"] for item in report["timeline"]] == [
        "screen_observed",
        "suggestion_raised",
        "progress_changed",
        "subgoal_completed",
        "screen_changed",
        "suggestion_changed",
        "progress_changed",
        "subgoal_completed",
    ]
    transition = next(item for item in report["timeline"] if item["kind"] == "screen_changed")
    assert transition["from_screen_id"] == "main_menu"
    assert transition["to_screen_id"] == "mail"
    decrease = next(
        item for item in report["timeline"]
        if item["kind"] == "progress_changed" and item["from"] == 200
    )
    assert decrease["from"] == 200
    assert decrease["to"] == 100
    assert decrease["aggregate_value"] == 200
    assert report["aggregate"]["progress"]["daily_points"] == 200


def test_repeated_lower_progress_does_not_duplicate_timeline_event(tmp_path):
    frames = make_frames(tmp_path, 3)
    calls = iter([
        result(snapshot(progress={"daily_points": 200})),
        result(snapshot(progress={"daily_points": 100})),
        result(snapshot(progress={"daily_points": 100})),
    ])

    report, _ = observer.observe_fixture_frames(
        frames,
        tmp_path / "out",
        Config(),
        perceiver=lambda cfg, path, task_id: next(calls),
    )

    events = [item for item in report["timeline"] if item["kind"] == "progress_changed"]
    assert [item["attempt"] for item in events] == [1, 2]
    assert events[1]["from"] == 200
    assert events[1]["to"] == 100
    assert events[1]["aggregate_value"] == 200
    assert report["aggregate"]["progress"]["daily_points"] == 200


def test_diagnostics_summarize_ocr_nn_and_dry_run_decision(tmp_path):
    frames = make_frames(tmp_path, 1)
    detailed = result(snapshot())
    detailed.update({
        "primary": "main_menu",
        "reason": "模板与NN一致",
        "sources": {"template": True, "nn": True},
        "ocr": [{"text": "开始探索", "score": 0.98, "rect": [1, 2, 3, 4]}],
        "decision": {
            "subgoal": "打开签到",
            "reason": "仅预览",
            "source": "task",
            "dry_run": True,
            "input_sent": False,
        },
        "elapsed_ms": {"ocr": 2.0},
    })

    report, _ = observer.observe_fixture_frames(
        frames,
        tmp_path / "out",
        Config(),
        perceiver=lambda cfg, path, task_id: detailed,
    )

    diagnostics = report["frames"][0]["diagnostics"]
    assert diagnostics["primary"] == "main_menu"
    assert diagnostics["ocr"] == [{"text": "开始探索", "score": 0.98}]
    assert diagnostics["nn_top_labels"] == []
    assert diagnostics["nn_ood_score"] == 0.1
    assert diagnostics["decision_dry_run"] is True
    assert diagnostics["decision_input_sent"] is False


def test_duplicate_frame_is_recorded_without_duplicate_subgoal_event(tmp_path):
    frames = [tmp_path / "same.png", tmp_path / "copy.png"]
    frames[0].write_bytes(b"same")
    frames[1].write_bytes(b"same")

    report, _ = observer.observe_fixture_frames(
        frames,
        tmp_path / "out",
        Config(),
        perceiver=lambda cfg, path, task_id: result(snapshot(done={"回到主界面"})),
    )

    kinds = [item["kind"] for item in report["timeline"]]
    assert kinds.count("duplicate_frame") == 1
    assert kinds.count("subgoal_completed") == 1
    assert report["frames"][1]["sha256"] == report["frames"][0]["sha256"]


def test_cli_fixture_mode_returns_json_report(tmp_path, capsys, monkeypatch):
    make_frames(tmp_path, 1)
    monkeypatch.setattr(
        observer,
        "_perceive_image",
        lambda cfg, path, task_id: result(snapshot()),
    )

    code = observer.main([
        "--out-dir", str(tmp_path / "out"),
        "--fixture-dir", str(tmp_path),
        "--task", "daily",
        "--max-attempts", "1",
    ])

    assert code == 1
    output = json.loads(capsys.readouterr().out)
    assert output["mode"] == "read_only_task_observer"
    assert output["stop_reason"] == "attempt_limit"
    assert output["input_controller_created"] is False


def task_menu_result(category_id: str, *, known: bool = True) -> dict:
    data = result(snapshot(screen_id="task_menu"))
    data["known"] = known
    meta = CATEGORIES[category_id]
    data["templates"] = []
    if meta["template_id"]:
        data["templates"].append({
            "template_id": meta["template_id"],
            "score": 0.99,
            "rect": [0, 0, 80, 100],
        })
    data["ocr"] = [
        {"text": "任务", "score": 0.99, "rect": [20, 20, 200, 30]},
        {"text": meta["title"], "score": 0.98, "rect": [20, 60, 200, 30]},
    ]
    return data


@pytest.mark.parametrize("category_id", list(CATEGORIES))
def test_observer_persists_task_menu_category(tmp_path, category_id):
    frames = make_frames(tmp_path, 1)
    report, code = observer.observe_fixture_frames(
        frames,
        tmp_path / "out",
        Config(),
        perceiver=lambda cfg, path, task_id: task_menu_result(category_id),
    )

    category = report["frames"][0]["task_menu_category"]
    assert code == 1
    assert category["known"] is True
    assert category["category"] == category_id
    assert category["input_controller_created"] is False
    assert category["keyboard_mouse_input_sent_to_game"] is False


def test_observer_omits_category_for_other_or_unknown_screens(tmp_path):
    frames = make_frames(tmp_path, 2)
    calls = iter([
        result(snapshot(screen_id="world")),
        task_menu_result("exploration", known=False),
    ])
    report, _ = observer.observe_fixture_frames(
        frames,
        tmp_path / "out",
        Config(),
        perceiver=lambda cfg, path, task_id: next(calls),
    )
    assert [frame["task_menu_category"] for frame in report["frames"]] == [None, None]


def test_observer_timeline_records_category_observed_changed_and_cleared(tmp_path):
    frames = make_frames(tmp_path, 3)
    calls = iter([
        task_menu_result("exploration"),
        task_menu_result("companion"),
        result(snapshot(screen_id="world")),
    ])
    report, _ = observer.observe_fixture_frames(
        frames,
        tmp_path / "out",
        Config(),
        perceiver=lambda cfg, path, task_id: next(calls),
    )
    events = [
        item for item in report["timeline"]
        if item["kind"].startswith("task_menu_category_")
    ]
    assert [item["kind"] for item in events] == [
        "task_menu_category_observed",
        "task_menu_category_changed",
        "task_menu_category_cleared",
    ]
    assert [item["attempt"] for item in events] == [1, 2, 3]
    assert events[0]["to_category"] == "exploration"
    assert events[1]["from_category"] == "exploration"
    assert events[1]["to_category"] == "companion"
    assert all(item["input_sent"] is False for item in events)


def test_observer_ignores_category_words_outside_title_roi(tmp_path):
    frames = make_frames(tmp_path, 1)
    data = task_menu_result("all_tasks")
    data["ocr"].append({
        "text": "冒险任务",
        "score": 0.99,
        "rect": [100, 300, 200, 30],
    })
    report, _ = observer.observe_fixture_frames(
        frames,
        tmp_path / "out",
        Config(),
        perceiver=lambda cfg, path, task_id: data,
    )
    category = report["frames"][0]["task_menu_category"]
    assert category["known"] is True
    assert category["category"] == "all_tasks"
    assert len(category["candidates"]) == 1


def test_observer_preserves_fail_closed_category_evidence(tmp_path):
    frames = make_frames(tmp_path, 1)
    ambiguous = task_menu_result("exploration")
    ambiguous["templates"].append({
        "template_id": CATEGORIES["companion"]["template_id"],
        "score": 0.98,
        "rect": [0, 0, 80, 100],
    })
    report, _ = observer.observe_fixture_frames(
        frames,
        tmp_path / "out",
        Config(),
        perceiver=lambda cfg, path, task_id: ambiguous,
    )
    category = report["frames"][0]["task_menu_category"]
    assert category["known"] is False
    assert category["category"] == "unknown"
    assert len(category["candidates"]) == 2
    assert "多个分类" in category["reason"]
