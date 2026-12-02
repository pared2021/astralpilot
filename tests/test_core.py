"""核心契约与配置的单元测试。"""

from __future__ import annotations

import hashlib
import json

import numpy as np
import pytest

from astralpilot.core.config import DEFAULTS, Config
from astralpilot.core.types import LOGICAL_H, LOGICAL_W, Action, ActionKind, Frame, Rect
from astralpilot.memory.experience import ExperienceStore, LabelRecord


def test_rect_ratio_is_resolution_independent():
    r = Rect.from_ratio(0.25, 0.5, 0.5, 0.6)
    assert (r.x, r.y, r.w, r.h) == (480, 540, 480, 108)
    assert r.center == (720, 594)


def test_rect_inset_and_clamp():
    # inset 内部会自动 clamp：搜索区域不允许出现负坐标 ROI
    r = Rect(10, 10, 100, 100).inset(20, 20)
    assert (r.x, r.y, r.w, r.h) == (0, 0, 130, 130)
    inner = Rect(500, 500, 100, 100).inset(30, 30)
    assert (inner.x, inner.y, inner.w, inner.h) == (470, 470, 160, 160)
    edge = Rect(LOGICAL_W - 20, LOGICAL_H - 20, 40, 40).inset(10, 10)
    assert edge.x2 <= LOGICAL_W and edge.y2 <= LOGICAL_H


def test_rect_iou():
    a = Rect(0, 0, 100, 100)
    assert a.iou(a) == 1.0
    assert a.iou(Rect(200, 200, 10, 10)) == 0.0
    assert abs(a.iou(Rect(50, 0, 100, 100)) - (5000 / 15000)) < 1e-6


def test_frame_logical_scaling_maps_coordinates_both_ways():
    big = np.zeros((1440, 2560, 3), np.uint8)
    f = Frame(image=big, seq=1)
    assert f.scale == pytest.approx(2560 / LOGICAL_W)
    assert f.scale_y == pytest.approx(1440 / LOGICAL_H)
    assert f.logical.shape == (LOGICAL_H, LOGICAL_W, 3)
    rx, ry = f.to_real(960, 540)
    assert (rx, ry) == (1280, 720)
    lx, ly = f.to_logical(rx, ry)
    assert (round(lx), round(ly)) == (960, 540)


def test_frame_native_resolution_skips_resize():
    img = np.zeros((LOGICAL_H, LOGICAL_W, 3), np.uint8)
    f = Frame(image=img)
    assert f.logical is img  # 不应产生副本


def test_action_describe_and_dict():
    a = Action.click(100, 200, reason="点按钮")
    assert a.describe() == "click(100,200)"
    assert a.to_dict()["kind"] == "click"
    h = Action.hold_move(["w", "a"], 1.25, dx=30)
    assert "hold" in h.describe() and "1.25" in h.describe()
    assert h.kind is ActionKind.HOLD_MOVE
    assert Action.noop().describe() == "noop"


@pytest.mark.parametrize("factory", [
    lambda: Action.click(1, 2),
    lambda: Action.press("esc"),
    lambda: Action.wait_for(0.5),
    lambda: Action.noop(),
    lambda: Action.turn(120, 3),
    lambda: Action.hold_move(["w"], 0.6, dx=10),
    lambda: Action.drag(1, 2, 3, 4),
    lambda: Action(ActionKind.TEXT, text="hi"),
])
def test_action_fields_are_never_shadowed_by_methods(factory):
    """回归测试：曾有 staticmethod `key()`/`wait()` 与同名字段冲突，
    类体内后定义的方法覆盖了字段默认值，使 a.key / a.wait 变成函数对象，
    导致 json.dumps 与 time.sleep 全部崩溃。任何字段都不允许是 callable。"""
    import dataclasses
    import json

    a = factory()
    for f in dataclasses.fields(a):
        v = getattr(a, f.name)
        assert not callable(v), f"字段 {f.name} 被同名方法遮蔽，值为 {v!r}"
    json.dumps(a.to_dict(), ensure_ascii=False)  # 必须可序列化
    assert isinstance(a.wait, float) and isinstance(a.key, str)


def test_no_resurrected_action_factory_names():
    """源码扫描回归测试：Action.key()/Action.wait() 曾因与字段同名引发严重 bug，
    工厂方法已改名 press()/wait_for()。禁止任何调用点复活旧名字。"""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    # 模式用拼接构造，避免本测试文件自身出现字面量而被扫到
    pat = re.compile("Action[.](key|wait)[(]")
    bad: list[str] = []
    for p in list((root / "astralpilot").rglob("*.py")) + list((root / "scripts").rglob("*.py")) \
            + list((root / "mockgame").rglob("*.py")):
        src = p.read_text(encoding="utf-8")
        for m in pat.finditer(src):
            bad.append(f"{p.relative_to(root)}: Action.{m.group(1)}(")
    assert not bad, f"发现已废弃的 Action 工厂调用: {bad[:6]}"


def test_action_wait_field_usable_by_controller():
    a = Action.wait_for(0.25, reason="等待")
    assert a.kind is ActionKind.WAIT
    assert isinstance(a.wait, float) and a.wait == pytest.approx(0.25)


def test_config_defaults_and_override_merge():
    cfg = Config({"perception": {"nn": {"threshold": 0.9}}})
    assert cfg.get("perception.nn.threshold") == 0.9
    # 未覆盖的兄弟键必须保留默认值
    assert cfg.get("perception.nn.input_width") == DEFAULTS["perception"]["nn"]["input_width"]
    assert cfg.get("perception.template.default_threshold") == 0.82
    assert cfg.get("no.such.key", "fallback") == "fallback"


def test_config_set_and_roundtrip(tmp_path):
    cfg = Config()
    cfg.set("capture.backend", "synthetic")
    p = cfg.save(tmp_path / "c.yaml")
    reloaded = Config.load(p)
    assert reloaded.get("capture.backend") == "synthetic"
    assert reloaded.get("action.humanize") is True


def test_human_frame_paths_survive_store_restart(tmp_path):
    database = tmp_path / "experience.db"
    store = ExperienceStore(database)
    store.add_label(LabelRecord(
        frame_path=str(tmp_path / "frame.png"), screen_id="world", labels="world", kind="human",
    ))
    store.add_label(LabelRecord(
        frame_path=str(tmp_path / "rejected.png"), screen_id="world", labels="world", kind="rejected",
    ))
    store.close()

    reopened = ExperienceStore(database)
    try:
        assert reopened.human_frame_paths() == {str(tmp_path / "frame.png")}
    finally:
        reopened.close()


def test_export_human_labels_jsonl_includes_consumed_and_filters_paths(tmp_path):
    store = ExperienceStore(tmp_path / "experience.db")
    pending_frame = tmp_path / "pending.png"
    consumed_frame = tmp_path / "consumed.png"
    pending_frame.write_bytes(b"pending frame")
    consumed_frame.write_bytes(b"consumed frame")
    pending_id = store.add_label(LabelRecord(
        frame_path=str(pending_frame), screen_id="world", labels="world;map", kind="human",
        teacher="gui", meta={"source": "fixture"},
    ))
    consumed_id = store.add_label(LabelRecord(
        frame_path=str(consumed_frame), screen_id="battle", labels="battle", kind="human",
        teacher="gui",
    ))
    store.add_label(LabelRecord(
        frame_path=str(tmp_path / "pseudo.png"), screen_id="world", labels="world", kind="pseudo",
    ))
    store.add_label(LabelRecord(
        frame_path=str(tmp_path / "rejected.png"), screen_id="world", labels="world", kind="rejected",
    ))
    store.mark_labels_consumed([consumed_id])
    before = store.label_stats()
    out = tmp_path / "export" / "human.jsonl"
    try:
        report = store.export_human_labels_jsonl(out, frame_paths=[pending_frame, consumed_frame])
        records = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
        assert report["written"] == 2
        assert set(report["label_ids"]) == {pending_id, consumed_id}
        assert report["missing_frames"] == []
        assert report["consumed"] is False
        assert {record["id"] for record in records} == {pending_id, consumed_id}
        assert all(record["kind"] == "human" for record in records)
        pending_record = next(record for record in records if record["id"] == pending_id)
        assert pending_record["labels"] == ["world", "map"]
        assert pending_record["meta"] == {"source": "fixture"}
        assert pending_record["frame_sha256"] == hashlib.sha256(pending_frame.read_bytes()).hexdigest()
        assert report["out_sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()
        assert store.label_stats() == before
    finally:
        store.close()


def test_export_human_labels_jsonl_reports_missing_frame_and_empty_filter(tmp_path):
    store = ExperienceStore(tmp_path / "experience.db")
    missing_id = store.add_label(LabelRecord(
        frame_path=str(tmp_path / "missing.png"), screen_id="world", labels="world", kind="human",
    ))
    try:
        out = tmp_path / "missing.jsonl"
        report = store.export_human_labels_jsonl(out)
        assert report["written"] == 0
        assert report["label_ids"] == []
        assert report["missing_frames"][0]["id"] == missing_id
        assert out.read_bytes() == b""
        assert store.label_stats()["pending"] == 1

        empty_out = tmp_path / "empty.jsonl"
        empty_report = store.export_human_labels_jsonl(empty_out, frame_paths=[])
        assert empty_report["written"] == 0
        assert empty_report["missing_frames"] == []
        assert empty_out.read_bytes() == b""
    finally:
        store.close()
