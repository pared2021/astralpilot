"""复核帧标签建议测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import suggest_target_rejection_labels as suggester


@pytest.mark.parametrize(("texts", "expected"), [
    (["Enter", "旁听", "与同伴们商讨对策"], "dialog"),
    (["继续", "下一步"], "dialog"),
    (["开始探索", "副本挑战"], "main_menu"),
    (["邮件", "一键领取"], "mail"),
    (["每日实训", "活跃度"], "daily_training"),
    (["光锥详情", "叠影"], "light_cone_detail"),
    (["签到", "已签到"], "sign_in"),
    (["派遣", "重新派遣"], "assign"),
    (["F", "开启"], "interact_prompt"),
])
def test_ocr_rules_propose_explainable_labels(texts, expected):
    proposal = suggester.propose_label({
        "ocr_texts": texts,
        "nn": {"labels": {expected: 0.8, "unknown": 0.2}},
    })

    assert proposal["proposed_label"] == expected
    assert proposal["proposal_source"] == "ocr_rules_v1"
    assert any(reason.startswith("ocr:") for reason in proposal["proposal_reason"])
    assert f"nn_top:{expected}" in proposal["proposal_reason"]


def test_no_ocr_evidence_does_not_propose():
    assert suggester.propose_label({"ocr_texts": [], "nn": {"labels": {"world": 0.9}}}) is None


def make_manifest(root: Path):
    manifest = {
        "schema_version": 1,
        "mode": "real_target_rejection_review",
        "records": [
            {
                "sha256": "a" * 64,
                "status": "pending_review",
                "reviewed": False,
                "human_label": None,
                "ocr_texts": ["Enter", "旁听"],
                "coverage_counted": False,
                "dataset_imported": False,
            },
            {
                "sha256": "b" * 64,
                "status": "reviewed",
                "reviewed": True,
                "human_label": "mail",
                "ocr_texts": ["邮件", "一键领取"],
                "coverage_counted": False,
                "dataset_imported": False,
            },
        ],
    }
    path = root / "review_manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    return path


def test_suggestions_do_not_change_review_or_import_state(tmp_path):
    manifest = make_manifest(tmp_path)

    result = suggester.suggest_labels(manifest, tmp_path / "proposal_report.json")

    assert result["proposed"] == 1
    assert result["skipped_reviewed"] == 1
    assert result["human_label_changed"] is False
    records = json.loads(manifest.read_text(encoding="utf-8"))["records"]
    assert records[0]["proposed_label"] == "dialog"
    assert records[0]["status"] == "pending_review"
    assert records[0]["human_label"] is None
    assert records[0]["coverage_counted"] is False
    assert records[0]["dataset_imported"] is False
    assert "proposed_label" not in records[1]
    assert records[1]["human_label"] == "mail"


def test_single_sha_selection_only_updates_one_record(tmp_path):
    manifest = make_manifest(tmp_path)

    result = suggester.suggest_labels(
        manifest, tmp_path / "proposal_report.json", sha256="a" * 64,
    )

    assert result["selected"] == 1
    assert result["proposed"] == 1
