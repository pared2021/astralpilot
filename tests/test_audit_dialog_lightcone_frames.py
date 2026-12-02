"""历史真实帧 dialog/light_cone_detail 候选审计测试。"""

from __future__ import annotations

import json

import cv2
import numpy as np
import pytest

from scripts import audit_dialog_lightcone_frames as auditor


def perception(screen_id: str, known: bool, confidence: float, ocr: list[dict]) -> dict:
    return {
        "screen_id": screen_id,
        "primary": screen_id,
        "known": known,
        "confidence": confidence,
        "ocr": ocr,
        "nn": {"known": known},
        "sources": {},
        "templates": [],
        "wall_ms": 1.0,
    }


def test_dialog_strong_requires_semantic_and_fusion():
    result = auditor.classify_label("dialog", perception(
        "dialog", True, 0.892,
        [{"text": "Enter", "score": 0.99}, {"text": "旁听", "score": 0.98}],
    ))
    assert result["status"] == "strong"
    assert result["matched_groups"] == ["Enter+旁听"]


def test_semantic_only_is_not_strong_without_known_fusion():
    result = auditor.classify_label("dialog", perception(
        "interact_prompt", False, 0.36,
        [{"text": "Enter", "score": 0.99}, {"text": "旁听", "score": 0.98}],
    ))
    assert result["status"] == "semantic_only"
    assert result["semantic_match"] is True


def test_low_score_and_cross_item_terms_are_rejected():
    low = auditor.classify_label("dialog", perception(
        "dialog", True, 0.9,
        [{"text": "Enter", "score": 0.99}, {"text": "旁听", "score": 0.79}],
    ))
    split = auditor.classify_label("dialog", perception(
        "dialog", True, 0.9,
        [{"text": "Enter旁", "score": 0.99}, {"text": "听", "score": 0.99}],
    ))
    assert low["status"] == "rejected"
    assert split["status"] == "rejected"


def test_light_cone_detail_semantic_groups_match():
    result = auditor.classify_label("light_cone_detail", perception(
        "light_cone_detail", True, 0.7381,
        [
            {"text": "光锥详情", "score": 0.99},
            {"text": "叠影", "score": 0.98},
            {"text": "消耗材料", "score": 0.97},
        ],
    ))
    assert result["status"] == "strong"
    assert result["matched_groups"] == ["光锥详情+叠影", "光锥详情+消耗材料"]


@pytest.mark.parametrize(("label", "ocr", "group"), [
    ("daily_reward", [{"text": "实训奖励", "score": 0.99}, {"text": "确认", "score": 0.98}], "实训奖励+确认"),
    ("mail", [{"text": "邮件", "score": 0.99}, {"text": "一键领取", "score": 0.98}], "邮件+一键领取"),
    ("sign_in", [{"text": "每日签到", "score": 0.99}], "每日签到"),
])
def test_missing_validation_labels_have_semantic_candidates(label, ocr, group):
    result = auditor.classify_label(label, perception(label, True, 0.8123, ocr))

    assert result["status"] == "strong"
    assert result["matched_groups"] == [group]


def test_audit_frames_deduplicates_and_summarizes(tmp_path):
    first = tmp_path / "first.png"
    second = tmp_path / "second.png"
    duplicate = tmp_path / "duplicate.png"
    for path, value in ((first, 10), (second, 20), (duplicate, 10)):
        assert cv2.imwrite(str(path), np.full((540, 960, 3), value, dtype=np.uint8))
    duplicate.write_bytes(first.read_bytes())

    def fake_perceive(frame, _assets_root, _device):
        if "first.png" in frame.source or "duplicate.png" in frame.source:
            return perception("dialog", True, 0.892, [
                {"text": "Enter", "score": 0.99},
                {"text": "旁听", "score": 0.98},
            ])
        return perception("light_cone_detail", True, 0.7381, [
            {"text": "光锥详情", "score": 0.99},
            {"text": "叠影", "score": 0.98},
        ])

    report = auditor.audit_frames(
        [tmp_path], max_frames=10, perceive_fn=fake_perceive,
    )

    assert report["files_seen"] == 3
    assert report["unique_frames_seen"] == 2
    assert report["duplicate_frames"] == 1
    assert report["frames_audited"] == 2
    assert report["counts"]["dialog"]["strong"] == 1
    assert report["counts"]["light_cone_detail"]["strong"] == 1
    assert report["gate"]["passed"] is True
    assert report["coverage_counted"] is False


def test_cli_writes_report_and_preserves_safety(tmp_path, monkeypatch, capsys):
    image = tmp_path / "frame.png"
    assert cv2.imwrite(str(image), np.full((540, 960, 3), 30, dtype=np.uint8))
    out = tmp_path / "report.json"
    monkeypatch.setattr(auditor, "audit_frames", lambda *args, **kwargs: {
        "files_seen": 1,
        "unique_frames_seen": 1,
        "duplicate_frames": 0,
        "frames_audited": 1,
        "invalid_frames": [],
        "counts": {"dialog": {"strong": 0, "semantic_only": 0, "rejected": 1}},
        "candidates": {"dialog": []},
        "gate": {"passed": False},
        "wall_ms": 1.0,
    })

    code = auditor.main(["--root", str(image), "--out", str(out)])

    report = json.loads(out.read_text(encoding="utf-8"))
    assert code == 0
    assert report["reuse_engine"] is False
    assert report["input_controller_created"] is False
    assert report["keyboard_mouse_input_sent"] is False
    assert "candidate_counts" in capsys.readouterr().out
