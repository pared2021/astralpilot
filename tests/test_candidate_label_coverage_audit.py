"""候选队列标签覆盖的只读审计测试；不导入、不训练、不连接游戏。"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

from scripts import audit_candidate_label_coverage as auditor


def _record(root: Path, label: str, *, value: int = 40, status: str = "pending_review",
            fixture: bool = False, reviewer: str | None = None) -> dict:
    frame = root / f"{label}_{value}.png"
    assert cv2.imwrite(str(frame), np.full((18, 32, 3), value, dtype=np.uint8))
    digest = hashlib.sha256(frame.read_bytes()).hexdigest()
    return {
        "sha256": digest,
        "proposed_label": label,
        "human_label": label if status != "pending_review" else None,
        "review_status": status,
        "reviewed": status != "pending_review",
        "reviewer": reviewer,
        "fixture": fixture,
        "candidate_status": "strong",
        "frame_path": str(frame),
    }


def _manifest(root: Path, name: str, records: list[dict]) -> Path:
    path = root / name
    path.write_text(json.dumps({
        "schema_version": 1,
        "mode": "audited_candidate_review",
        "records": records,
    }), encoding="utf-8")
    return path


def test_audit_counts_real_valid_candidates_and_separates_fixtures(tmp_path):
    daily = _record(tmp_path, "daily_reward")
    mail = _record(tmp_path, "mail", value=60, status="reviewed", fixture=True,
                   reviewer="test-reviewer")
    sign_in = _record(tmp_path, "sign_in", value=80)
    sign_in["sha256"] = "0" * 64
    manifest = _manifest(tmp_path, "review_manifest.json", [daily, mail, sign_in])

    report = auditor.audit_candidate_manifests(
        [manifest], ["daily_reward", "mail", "sign_in"]
    )

    assert report["ok"] is False
    assert report["missing_labels"] == ["mail", "sign_in"]
    assert report["labels"]["daily_reward"]["real_valid_images"] == 1
    assert report["labels"]["daily_reward"]["review_status"] == {"pending_review": 1}
    assert report["labels"]["mail"]["fixture_records"] == 1
    assert report["labels"]["mail"]["real_valid_images"] == 0
    assert report["labels"]["sign_in"]["invalid_records"][0]["reason"] == "sha256_mismatch"
    assert report["safety"]["keyboard_mouse_input_sent"] is False


def test_audit_deduplicates_identical_candidates_across_manifests(tmp_path):
    record = _record(tmp_path, "daily_reward")
    first = _manifest(tmp_path, "first_manifest.json", [record])
    second = _manifest(tmp_path, "second_manifest.json", [record])

    report = auditor.audit_candidate_manifests([first, second], ["daily_reward"])

    assert report["labels"]["daily_reward"]["raw_records"] == 2
    assert report["labels"]["daily_reward"]["unique_records"] == 1
    assert report["labels"]["daily_reward"]["real_valid_images"] == 1
    assert report["missing_labels"] == []
    assert report["ok"] is True


def test_audit_cli_help_exposes_read_only_entry():
    result = subprocess.run(
        [sys.executable, "-m", "scripts.audit_candidate_label_coverage", "--help"],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "--manifest" in result.stdout
    assert "--labels" in result.stdout
