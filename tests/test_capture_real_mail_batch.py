"""有界真实邮件批次采集的单元测试（全部使用 fake 组件，不发送真实输入）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import capture_real_mail_batch as batch

MAIL = batch.MAIL
PHONE = batch.PHONE_MENU


def make_probe(
    kind: str,
    *,
    index: int = 0,
    texts: tuple[str, ...] = (),
    template: bool = False,
    confidence: float = 0.9,
    known: bool = True,
):
    screen_id = kind if kind not in (batch.DANGER, batch.UNKNOWN) else "unknown"
    ocr = [
        {"text": text, "score": 0.98, "rect": [200 + i * 10, 200, 120, 36]}
        for i, text in enumerate(texts)
    ]
    templates = []
    if template:
        templates.append({
            "template_id": "real/world/btn_phone_real_1",
            "score": 0.91,
            "rect": [20, 20, 60, 60],
        })
    perception = {
        "screen_id": screen_id,
        "known": known,
        "confidence": confidence,
        "ocr": ocr,
        "templates": templates,
    }
    return batch.make_probe(perception, f"probe_{index:03d}.png", f"sha-{kind}-{index}")


def mail_probe(index: int = 0):
    return make_probe(MAIL, index=index, texts=("邮件", "一键领取"))


def phone_probe(index: int = 0):
    return make_probe(PHONE, index=index, texts=("星际和平指南", "邮件", "任务"))


def world_probe(index: int = 0, *, template: bool = True):
    return make_probe("world", index=index, template=template)


class Harness:
    def __init__(self, probes, capture_results=None):
        self.probes = list(probes)
        self.index = 0
        self.clock = 0.0
        self.advance = 0.0
        self.actions: list[dict] = []
        self.released = 0
        self.closed = 0
        self.capture_calls = 0
        self.capture_results = capture_results if capture_results is not None else [ok_capture()]

    def probe(self):
        probe = self.probes[min(self.index, len(self.probes) - 1)]
        self.index += 1
        self.clock += self.advance
        return probe

    def act(self, spec, before):
        self.actions.append(dict(spec))
        return {"ok": True, "sent": True}

    def capture(self, count):
        self.capture_calls += 1
        return list(self.capture_results[:count])

    def sleep(self, seconds):
        self.clock += seconds

    def release(self):
        self.released += 1

    def close(self):
        self.closed += 1

    def deps(self, *, execute=True):
        return batch.SessionDeps(
            probe=self.probe,
            act=self.act,
            capture_frames=self.capture,
            sleep=self.sleep,
            clock=lambda: self.clock,
            release_all=self.release,
            close=self.close,
            guard_ready=lambda: (True, ""),
            environment={"game_version": "4.7.0"},
            input_backend="win32" if execute else "none",
            controller_created=execute,
            authorization_path="authorization.json",
            window={"hwnd": 1, "title": "崩坏：星穹铁道"},
        )


def ok_capture(sha: str = "a" * 64, index: int = 1):
    return {
        "captured": True,
        "stop_reason": "target_observed",
        "report_path": f"target_{index:02d}/target_capture_report.json",
        "capture": {
            "path": f"target_{index:02d}/corpus/mail_{index}.png",
            "label": MAIL,
            "captured_at": "2026-11-29T00:00:00+00:00",
            "sha256": sha,
            "width": 1920,
            "height": 1080,
            "source_kind": "window_capture",
        },
        "attempts": [{"attempt": 1}],
    }


def rejected_capture(index: int = 1):
    return {
        "captured": False,
        "stop_reason": "attempt_limit",
        "report_path": f"target_{index:02d}/target_capture_report.json",
        "capture": None,
        "attempts": [{"attempt": 1}, {"attempt": 2}],
    }


def run(tmp_path: Path, harness: Harness, **kwargs):
    defaults = dict(
        execute=True,
        session_label="a",
        scrolls=0,
        frames=2,
        max_clicks=8,
        max_scrolls=2,
        timeout=600.0,
    )
    defaults.update(kwargs)
    return batch.run_session(tmp_path, deps=harness.deps(execute=defaults["execute"]), **defaults)


def test_dry_run_plan_never_creates_controller(tmp_path, monkeypatch, capsys):
    harness = Harness([world_probe()])

    def fake_build(out_dir, **kwargs):
        assert kwargs["execute"] is False
        return harness.deps(execute=False)

    monkeypatch.setattr(batch, "build_real_deps", fake_build)
    code = batch.main(["--out", str(tmp_path / "session_a"), "--frames", "2"])
    assert code == 0
    report = json.loads((tmp_path / "session_a" / "dry_run_plan.json").read_text(encoding="utf-8"))
    assert report["dry_run"] is True
    assert report["input_controller_created"] is False
    assert report["keyboard_mouse_input_sent"] is False
    assert report["feasible"] is True
    assert [step["name"] for step in report["plan"]][:2] == [
        "press_escape", "click_mail_tab",
    ]
    assert harness.actions == []
    assert harness.capture_calls == 0
    assert harness.closed == 1


def test_unknown_start_is_rejected_without_actions(tmp_path):
    harness = Harness([make_probe(batch.UNKNOWN)])
    report, code = run(tmp_path, harness)
    assert code == 1
    assert report["stop_reason"] == "blocked"
    assert "界面未知" in report["error"]
    assert harness.actions == []
    assert harness.released == 1


def test_danger_text_is_rejected_even_on_known_screen(tmp_path):
    harness = Harness([make_probe("world", texts=("充值", "开始探索"))])
    report, code = run(tmp_path, harness)
    assert code == 1
    assert report["stop_reason"] == "blocked"
    assert report["probes"][0]["kind"] == batch.DANGER
    assert harness.actions == []


def test_navigation_reaches_mail_and_captures(tmp_path):
    harness = Harness(
        [world_probe(), phone_probe(), mail_probe(), mail_probe(), mail_probe()],
        capture_results=[ok_capture("b" * 64, 1), ok_capture("c" * 64, 2)],
    )
    report, code = run(tmp_path, harness)
    assert code == 0
    assert report["captured"] is True
    assert report["navigation"]["status"] == "arrived"
    assert report["navigation"]["final_kind"] == MAIL
    names = [step["action"] for step in report["steps"]]
    assert names == ["press_escape", "click_mail_tab"]
    assert harness.actions[0]["reason"].startswith("Esc")
    assert harness.actions[1]["reason"] == "点击 OCR 全词「邮件」"
    assert report["capture"]["accepted"] == 2
    assert report["keyboard_mouse_input_sent"] is True
    assert report["input_controller_created"] is True


def test_postcondition_failure_retries_once_then_releases(tmp_path):
    harness = Harness([phone_probe()] * 40)
    report, code = run(tmp_path, harness, timeout=120.0)
    assert code == 1
    assert report["stop_reason"] == "postcondition"
    assert len(harness.actions) == 2
    assert harness.released == 1
    assert report["counters"]["clicks"] == 2


def test_timeout_stops_navigation(tmp_path):
    harness = Harness([make_probe("world", template=False)] * 40)
    harness.advance = 1.0
    report, code = run(tmp_path, harness, timeout=1.5)
    assert code == 1
    assert report["stop_reason"] == "timeout"
    assert harness.released == 1


def test_click_limit_blocks_retry(tmp_path):
    harness = Harness([phone_probe()] * 40)
    report, code = run(tmp_path, harness, max_clicks=1, timeout=120.0)
    assert code == 1
    assert report["stop_reason"] == "limit"
    assert len(harness.actions) == 1


def test_scroll_session_marks_second_group(tmp_path):
    harness = Harness([mail_probe()] * 20)
    report, code = run(tmp_path, harness, session_label="b", scrolls=2)
    assert code == 0
    assert [step["action"] for step in report["steps"]] == ["scroll", "scroll"]
    amounts = [spec.get("amount") for spec in harness.actions]
    assert amounts == [-3, -3]
    assert report["counters"]["scrolls"] == 2
    assert report["navigation"]["start_kind"] == MAIL


def test_scroll_limit_is_enforced(tmp_path):
    harness = Harness([mail_probe()] * 40)
    report, code = run(tmp_path, harness, scrolls=3, max_scrolls=2)
    assert code == 1
    assert report["stop_reason"] == "limit"
    assert report["counters"]["scrolls"] == 2


def test_admission_gate_rejection_is_kept_as_evidence(tmp_path):
    harness = Harness(
        [mail_probe()] * 5,
        capture_results=[rejected_capture(1), rejected_capture(2)],
    )
    report, code = run(tmp_path, harness)
    assert code == 1
    assert report["stop_reason"] == "admission"
    assert report["captured"] is False
    assert report["capture"]["accepted"] == 0
    assert len(report["capture"]["rejected"]) == 2
    draft = json.loads((tmp_path / "manifest_draft.json").read_text(encoding="utf-8"))
    assert draft["frames"] == []
    assert draft["status"] == "pending_blind_review"
    assert draft["upload_allowed"] is False


def test_log_and_manifest_bind_hashes_and_flags(tmp_path):
    harness = Harness(
        [phone_probe(), mail_probe(), mail_probe(), mail_probe(), mail_probe()],
        capture_results=[ok_capture("d" * 64, 1), rejected_capture(2)],
    )
    report, code = run(tmp_path, harness)
    assert code == 0
    lines = [
        json.loads(line)
        for line in (tmp_path / "capture_log.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    events = [line["event"] for line in lines]
    assert "session_start" in events and "session_end" in events
    assert "probe" in events and "action" in events and "capture" in events
    probe_line = next(line for line in lines if line["event"] == "probe")
    for key in ("kind", "screen_id", "confidence", "known", "texts", "path", "sha256"):
        assert key in probe_line

    draft = json.loads((tmp_path / "manifest_draft.json").read_text(encoding="utf-8"))
    assert draft["material_type"] == "real"
    assert draft["privacy"] == "contains_account_info"
    assert draft["license"] == "user-provided-local-only"
    assert draft["upload_allowed"] is False
    assert draft["game_version"] == "4.7.0"
    assert draft["source"]["keyboard_mouse_input_sent"] is True
    assert draft["source"]["method"] == "window_capture"
    assert len(draft["frames"]) == 1
    frame = draft["frames"][0]
    assert frame["sha256"] == "d" * 64
    assert frame["label"] == MAIL
    assert frame["admission"] == "accepted"
    assert draft["rejected"] == ["target_02/target_capture_report.json"]
    assert report["capture"]["rejected"][0]["attempt_count"] == 2


def test_phone_menu_icon_without_ocr_text_uses_sidebar_point(tmp_path):
    icon_only = make_probe(PHONE, texts=("指南", "任务"), index=0)
    harness = Harness([icon_only, mail_probe(1), mail_probe(2)])
    report, code = run(tmp_path, harness)
    assert code == 0
    assert [step["action"] for step in report["steps"]] == ["click_mail_sidebar"]
    spec = harness.actions[0]
    assert (spec["x"], spec["y"]) == (1860, 272)
    assert report["navigation"]["final_kind"] == MAIL


def test_dry_run_plan_for_icon_only_phone_menu(tmp_path, monkeypatch):
    icon_only = make_probe(PHONE, texts=("指南", "任务"))
    harness = Harness([icon_only])
    monkeypatch.setattr(batch, "build_real_deps", lambda out_dir, **kw: harness.deps(execute=False))
    code = batch.main(["--out", str(tmp_path / "plan")])
    assert code == 0
    report = json.loads((tmp_path / "plan" / "dry_run_plan.json").read_text(encoding="utf-8"))
    assert report["plan"][0]["name"] == "click_mail_sidebar"
    assert report["plan"][0]["x"] == 1860 and report["plan"][0]["y"] == 272


def test_execute_requires_ready_guard(tmp_path):
    harness = Harness([mail_probe()] * 5)
    deps = harness.deps(execute=True)
    deps.guard_ready = lambda: (False, "hooks failed")
    report, code = batch.run_session(
        tmp_path, execute=True, deps=deps, frames=1,
    )
    assert code == 1
    assert report["stop_reason"] == "refused"
    assert "守卫" in report["error"]
    assert harness.actions == []


def test_invalid_limits_raise(tmp_path):
    harness = Harness([mail_probe()])
    with pytest.raises(ValueError):
        batch.run_session(tmp_path, deps=harness.deps(), frames=0)
    with pytest.raises(ValueError):
        batch.run_session(tmp_path, deps=harness.deps(), scrolls=-1)
    with pytest.raises(ValueError):
        batch.run_session(tmp_path, deps=harness.deps(), timeout=0)