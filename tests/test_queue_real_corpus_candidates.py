"""真实语料审计报告转复核队列测试；不连接游戏、不导入、不训练。"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

from scripts import queue_real_corpus_candidates as bridge


def _report(root: Path, *, source_kind: str = "real_offline_corpus",
            status: str = "strong") -> tuple[Path, str]:
    frame = root / "mail.png"
    assert cv2.imwrite(str(frame), np.full((1080, 1920, 3), 40, dtype=np.uint8))
    digest = hashlib.sha256(frame.read_bytes()).hexdigest()
    evidence = [
        {"text": "邮件", "score": 0.99, "rect": [10, 10, 80, 30]},
        {"text": "一键领取", "score": 0.98, "rect": [100, 10, 100, 30]},
    ]
    result = {
        "status": status,
        "reason": "semantic+fusion" if status == "strong" else "semantic_without_strong_fusion",
        "semantic_match": True,
        "matched_groups": ["邮件+一键领取"],
        "ocr_texts": ["邮件", "一键领取"],
        "ocr_evidence": evidence,
        "screen_id": "mail",
        "known": status == "strong",
        "confidence": 0.93 if status == "strong" else 0.36,
    }
    row = {
        "manifest": str(root / "corpus" / "manifest.json"),
        "manifest_index": 0,
        "path": str(frame),
        "sha256": digest,
        "label": "mail",
        "source_kind": "window_capture",
        "width": 1920,
        "height": 1080,
        "screen_id": "mail",
        "known": status == "strong",
        "confidence": result["confidence"],
        "ocr": evidence,
        "nn": {"known": status == "strong"},
        "templates": [],
        "sources": {"ocr": 0.9},
        "perception_wall_ms": 1.0,
        "labels": {"mail": result},
    }
    candidate = {
        "manifest": row["manifest"],
        "manifest_index": 0,
        "path": str(frame),
        "sha256": digest,
        "source_kind": "window_capture",
        "status": status,
        "confidence": result["confidence"],
        "matched_groups": result["matched_groups"],
        "screen_id": "mail",
        "known": result["known"],
    }
    report = {
        "schema_version": 1,
        "mode": "read_only_real_corpus_candidate_audit",
        "source_kind": source_kind,
        "labels": ["mail"],
        "min_confidence": 0.45,
        "min_ocr_score": 0.8,
        "frames": [row],
        "candidates": {"mail": [candidate]},
        "counts": {"mail": {"strong": int(status == "strong"), "semantic_only": int(status == "semantic_only"), "rejected": 0}},
        "invalid_frames": [],
        "manifest_errors": [],
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "coverage_counted": False,
        "dataset_imported": False,
        "model_trained": False,
    }
    path = root / "audit.json"
    path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    return path, digest


def test_strong_real_candidate_is_queued(tmp_path):
    audit, digest = _report(tmp_path)

    result = bridge.queue_real_corpus_candidates(audit, tmp_path / "review")

    manifest = json.loads((tmp_path / "review" / "review_manifest.json").read_text(encoding="utf-8"))
    assert result["queued"] == 1
    assert manifest["records"][0]["sha256"] == digest
    assert manifest["records"][0]["proposed_label"] == "mail"
    assert manifest["records"][0]["review_status"] == "pending_review"
    assert manifest["source_report_sha256"] == hashlib.sha256(Path(result["queue_report"]).read_bytes()).hexdigest()
    assert result["coverage_counted"] is False


def test_fixture_audit_report_is_rejected(tmp_path):
    audit, _ = _report(tmp_path, source_kind="fixture_pipeline_validation")

    with pytest.raises(ValueError, match="source_kind"):
        bridge.queue_real_corpus_candidates(audit, tmp_path / "review")

    assert not (tmp_path / "review" / "review_manifest.json").exists()


def test_semantic_only_candidate_is_not_queued(tmp_path):
    audit, _ = _report(tmp_path, status="semantic_only")

    with pytest.raises(ValueError, match="strong"):
        bridge.queue_real_corpus_candidates(audit, tmp_path / "review")

    assert not (tmp_path / "review" / "review_manifest.json").exists()


def test_bridge_cli_help_exposes_read_only_entry():
    result = subprocess.run(
        [sys.executable, "-m", "scripts.queue_real_corpus_candidates", "--help"],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "--audit-report" in result.stdout
    assert "--out-dir" in result.stdout
