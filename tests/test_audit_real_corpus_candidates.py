"""真实 corpus manifest 候选批量审计测试；不连接游戏、不导入、不训练。"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

from scripts import audit_real_corpus_candidates as auditor


def _frame(root: Path, name: str, *, value: int = 40, source_kind: str = "window_capture",
           label: str = "world") -> dict:
    path = root / name
    assert cv2.imwrite(str(path), np.full((540, 960, 3), value, dtype=np.uint8))
    return {
        "path": str(path),
        "label": label,
        "source_kind": source_kind,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "width": 960,
        "height": 540,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    }


def _manifest(root: Path, name: str, frames: list[dict]) -> Path:
    path = root / name
    path.write_text(json.dumps({"schema_version": 1, "frames": frames}), encoding="utf-8")
    return path


def _perceive(frame, _assets_root, _device):
    return {
        "screen_id": "mail",
        "primary": "mail",
        "known": True,
        "confidence": 0.91,
        "ocr": [
            {"text": "邮件", "score": 0.99, "rect": [10, 10, 40, 20]},
            {"text": "一键领取", "score": 0.98, "rect": [60, 10, 40, 20]},
        ],
        "nn": {"known": True},
        "sources": {},
        "templates": [],
        "wall_ms": 1.0,
    }


def test_batch_audit_excludes_fixtures_and_deduplicates_real_frames(tmp_path):
    real = _frame(tmp_path, "real.png")
    fixture = _frame(tmp_path, "fixture.png", value=80, source_kind="fixture", label="mail")
    first = _manifest(tmp_path, "first.json", [real, fixture])
    second = _manifest(tmp_path, "second.json", [real])

    report = auditor.audit_corpus_manifests(
        [first, second], labels=["mail"], perceive_fn=_perceive
    )

    assert report["real_frames_seen"] == 1
    assert report["fixture_frames_excluded"] == 1
    assert report["duplicate_frames"] == 1
    assert report["frames_audited"] == 1
    assert report["frames"][0]["labels"]["mail"]["status"] == "strong"
    assert report["min_confidence"] == 0.45
    assert report["min_ocr_score"] == 0.8
    assert report["counts"]["mail"]["strong"] == 1
    assert report["candidates"]["mail"][0]["source_kind"] == "window_capture"
    assert report["coverage_counted"] is False


def test_batch_audit_reports_hash_mismatch_without_candidate(tmp_path):
    frame = _frame(tmp_path, "real.png")
    frame["sha256"] = "0" * 64
    manifest = _manifest(tmp_path, "manifest.json", [frame])

    report = auditor.audit_corpus_manifests(
        [manifest], labels=["mail"], perceive_fn=_perceive
    )

    assert report["frames_audited"] == 0
    assert report["invalid_frames"][0]["reason"] == "sha256_mismatch"
    assert report["candidates"]["mail"] == []
    assert report["gate"]["passed"] is False


def test_batch_audit_excludes_rejected_manifest_directory(tmp_path):
    rejected = tmp_path / "rejected_misclassified" / "corpus"
    rejected.mkdir(parents=True)
    manifest = rejected / "manifest.json"
    manifest.write_text(json.dumps({
        "schema_version": 1,
        "frames": [{"path": str(rejected / "missing.png"), "sha256": "0" * 64}],
    }), encoding="utf-8")

    report = auditor.audit_corpus_manifests([manifest], labels=["mail"], perceive_fn=_perceive)

    assert report["excluded_manifests"] == [str(manifest)]
    assert report["invalid_frames"] == []
    assert report["frames_audited"] == 0


def test_batch_audit_cli_help_exposes_read_only_entry():
    result = subprocess.run(
        [sys.executable, "-m", "scripts.audit_real_corpus_candidates", "--help"],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "--manifest" in result.stdout
    assert "--label" in result.stdout
    assert "--out" in result.stdout
