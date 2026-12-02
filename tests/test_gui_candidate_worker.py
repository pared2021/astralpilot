"""GUI 候选审计 worker 测试；不连接游戏、不导入、不训练。"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from astralpilot.gui.workers import run_candidate_audit_queue


def _capture_report(root: Path, *, source_kind: str = "window_capture") -> tuple[Path, Path]:
    manifest = root / "corpus" / "manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"schema_version": 1, "frames": []}), encoding="utf-8")
    report = root / "target_capture_report.json"
    report.write_text(json.dumps({
        "schema_version": 1,
        "mode": "read_only_target_capture",
        "captured": True,
        "capture": {"label": "mail", "source_kind": source_kind, "manifest_path": str(manifest)},
    }), encoding="utf-8")
    return report, manifest


def test_worker_audits_and_queues_strong_candidate(tmp_path, monkeypatch):
    from scripts import audit_real_corpus_candidates as audit_module
    from scripts import queue_real_corpus_candidates as queue_module
    from scripts import verify_real_mode as real_mode

    capture, manifest = _capture_report(tmp_path)
    audit = {"counts": {"mail": {"strong": 1, "semantic_only": 0, "rejected": 0}}}
    queued = {"queued": 1, "pending_review": 1}
    audit_fn = Mock(return_value=audit)
    queue_fn = Mock(return_value=queued)
    monkeypatch.setattr(audit_module, "audit_corpus_manifests", audit_fn)
    monkeypatch.setattr(queue_module, "queue_real_corpus_candidates", queue_fn)
    runner = Mock()
    monkeypatch.setattr(real_mode, "RealPerceptionRunner", Mock(return_value=runner))

    result = run_candidate_audit_queue(
        object(), capture, label="mail",
        audit_report_path=tmp_path / "candidate_audit" / "report.json",
        queue_dir=tmp_path / "candidate_review",
    )

    assert result["queue"] == queued
    assert result["queue_error"] == ""
    assert audit_fn.call_args.args[0] == [manifest]
    assert audit_fn.call_args.kwargs["labels"] == ["mail"]
    frame = object()
    audit_fn.call_args.kwargs["perceive_fn"](frame, "assets/templates", "auto")
    runner.perceive.assert_called_once_with(frame)
    queue_fn.assert_called_once()
    assert result["dataset_imported"] is False
    assert result["keyboard_mouse_input_sent"] is False


def test_worker_returns_no_candidate_as_normal_result(tmp_path, monkeypatch):
    from scripts import audit_real_corpus_candidates as audit_module
    from scripts import queue_real_corpus_candidates as queue_module
    from scripts import verify_real_mode as real_mode

    capture, _ = _capture_report(tmp_path)
    monkeypatch.setattr(audit_module, "audit_corpus_manifests", Mock(return_value={"counts": {}}))
    monkeypatch.setattr(
        queue_module,
        "queue_real_corpus_candidates",
        Mock(side_effect=ValueError("审计报告中没有选中标签的候选")),
    )
    monkeypatch.setattr(real_mode, "RealPerceptionRunner", Mock())

    result = run_candidate_audit_queue(
        object(), capture, label="mail",
        audit_report_path=tmp_path / "candidate_audit" / "report.json",
        queue_dir=tmp_path / "candidate_review",
    )

    assert result["queue"] is None
    assert "没有选中标签的候选" in result["queue_error"]


def test_worker_rejects_fixture_capture_source(tmp_path, monkeypatch):
    from scripts import audit_real_corpus_candidates as audit_module

    capture, _ = _capture_report(tmp_path, source_kind="fixture")
    audit_fn = Mock()
    monkeypatch.setattr(audit_module, "audit_corpus_manifests", audit_fn)

    with pytest.raises(ValueError, match="真实窗口截图"):
        run_candidate_audit_queue(
            object(), capture, label="mail",
            audit_report_path=tmp_path / "candidate_audit" / "report.json",
            queue_dir=tmp_path / "candidate_review",
        )
    audit_fn.assert_not_called()
