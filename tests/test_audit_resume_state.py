"""恢复期状态漂移审计器的确定性测试与负对照。"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from scripts import audit_resume_state as resume

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
HEAD = "a" * 40
LEDGER = "data/reports/objective_rounds.jsonl"
OBJECTIVE_V1 = "data/reports/handoff/original_objective.txt"
OBJECTIVE_V2 = "data/reports/handoff/original_objective_v2.txt"
LABEL_POLICY = "data/reports/objective_rounds/objective_031_map_label_policy/label_policy_audit_final.json"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git_state(**overrides: Any) -> dict[str, Any]:
    state = {
        "available": True,
        "head": HEAD,
        "head_committed_at": "2026-12-04T00:00:00+00:00",
        "dirty_files": ["github_sync.json"],
        "untracked_files": [],
    }
    state.update(overrides)
    return state


def _make_root(root: Path, *, objective_file: str = OBJECTIVE_V1) -> Path:
    (root / "data/reports/handoff").mkdir(parents=True, exist_ok=True)
    (root / OBJECTIVE_V1).write_text("目标 v1：每日、主线、宝箱、锄大地。\n", encoding="utf-8")
    (root / OBJECTIVE_V2).write_text("目标 v2：每日、主线、宝箱、锄大地。\n", encoding="utf-8")
    (root / LEDGER).parent.mkdir(parents=True, exist_ok=True)
    ledger_meta = {
        "record_type": "meta",
        "schema_version": 1,
        "objective_path": OBJECTIVE_V1,
        "objective_sha256": _sha256(root / OBJECTIVE_V1),
        "scope": "rounds_started_after_objective_registration",
    }
    (root / LEDGER).write_text(json.dumps(ledger_meta, ensure_ascii=False) + "\n", encoding="utf-8")
    (root / "github_sync.json").write_text(json.dumps({
        "status": "synced",
        "last_successful_commit_sha": HEAD,
        "pending_files": [],
        "failure_reason": None,
    }, ensure_ascii=False), encoding="utf-8")
    policy_path = root / LABEL_POLICY
    policy_path.parent.mkdir(parents=True, exist_ok=True)
    policy_path.write_text(json.dumps({
        "policy_status": "pending_user_confirmation",
        "user_confirmation_required": True,
        "labels": {"loading": {}, "login": {}, "story_complete": {}},
    }, ensure_ascii=False), encoding="utf-8")
    handoff = {
        "generated_at": "2026-12-05T00:00:00+00:00",
        "objective": (root / objective_file).read_text(encoding="utf-8"),
        "objective_file": objective_file,
        "process_state": {"uncommitted_files": ["github_sync.json"]},
        "safety_boundary": {"mode": "learning_first_read_only", "real_input_authorized": False},
        "evidence_files": [{"path": LEDGER, "sha256": _sha256(root / LEDGER)}],
    }
    (root / "handoff.json").write_text(json.dumps(handoff, ensure_ascii=False), encoding="utf-8")
    return root


def _audit(root: Path, **kwargs: Any) -> dict[str, Any]:
    kwargs.setdefault("git_state", _git_state())
    kwargs.setdefault("now", NOW)
    return resume.audit_resume_state(root, **kwargs)


def _finding(report: dict[str, Any], identifier: str) -> dict[str, Any]:
    for item in report["findings"]:
        if item["id"] == identifier:
            return item
    raise AssertionError(f"finding not present: {identifier}")


def test_clean_state_reports_no_drift(tmp_path: Path) -> None:
    root = _make_root(tmp_path)

    report = _audit(root)

    assert report["status"] == "clean"
    assert report["summary"]["drift"] == 0
    assert report["summary"]["blocked"] == 0
    assert report["summary"]["gate"] == 1
    assert resume.resume_exit_code(report) == 0
    assert _finding(report, "label_policy_confirmation")["status"] == "gate"


def test_worktree_file_missing_from_handoff_is_drift(tmp_path: Path) -> None:
    root = _make_root(tmp_path)

    report = _audit(root, git_state=_git_state(dirty_files=["github_sync.json", "handoff.json"]))

    finding = _finding(report, "worktree_vs_handoff_process_state")
    assert finding["status"] == "drift"
    assert finding["observed"]["missing_from_handoff"] == ["handoff.json"]
    assert resume.resume_exit_code(report) == 1


def test_stale_handoff_process_state_is_drift(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    handoff = json.loads((root / "handoff.json").read_text(encoding="utf-8"))
    handoff["process_state"]["uncommitted_files"] = ["github_sync.json", "HANDOFF.md"]
    (root / "handoff.json").write_text(json.dumps(handoff, ensure_ascii=False), encoding="utf-8")

    report = _audit(root)

    finding = _finding(report, "worktree_vs_handoff_process_state")
    assert finding["status"] == "drift"
    assert finding["observed"]["stale_in_handoff"] == ["HANDOFF.md"]


def test_objective_file_binding_mismatch_is_drift(tmp_path: Path) -> None:
    root = _make_root(tmp_path, objective_file=OBJECTIVE_V2)

    report = _audit(root)

    finding = _finding(report, "objective_file_binding")
    assert finding["status"] == "drift"
    assert finding["expected"] == OBJECTIVE_V1
    assert finding["observed"] == OBJECTIVE_V2


def test_tampered_ledger_objective_hash_is_drift(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    lines = (root / LEDGER).read_text(encoding="utf-8").splitlines()
    meta = json.loads(lines[0])
    meta["objective_sha256"] = "0" * 64
    (root / LEDGER).write_text(json.dumps(meta, ensure_ascii=False) + "\n", encoding="utf-8")

    report = _audit(root)

    assert _finding(report, "ledger_objective_hash")["status"] == "drift"
    assert _finding(report, "ledger_evidence_binding")["status"] == "drift"


def test_current_objective_difference_is_drift(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    current = tmp_path / "current_objective.txt"
    current.write_text("目标 v1：每日、主线、宝箱、锄大地。\n新增一行差异。\n", encoding="utf-8")

    report = _audit(root, current_objective=current)

    finding = _finding(report, "current_objective_vs_frozen")
    assert finding["status"] == "drift"
    assert finding["observed"]["diff_line_counts"]["ledger_meta"] == 1


def test_current_objective_matching_frozen_is_ok(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    current = tmp_path / "current_objective.txt"
    current.write_text((root / OBJECTIVE_V1).read_text(encoding="utf-8"), encoding="utf-8")

    report = _audit(root, current_objective=current)

    assert _finding(report, "current_objective_vs_frozen")["status"] == "ok"
    assert report["status"] == "clean"


def test_github_sync_head_mismatch_is_drift(tmp_path: Path) -> None:
    root = _make_root(tmp_path)

    report = _audit(root, git_state=_git_state(head="b" * 40))

    assert _finding(report, "github_sync_head")["status"] == "drift"


def test_pending_sync_state_is_drift(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    (root / "github_sync.json").write_text(json.dumps({
        "status": "pending",
        "last_successful_commit_sha": HEAD,
        "pending_files": ["scripts/audit_resume_state.py"],
    }, ensure_ascii=False), encoding="utf-8")

    report = _audit(root)

    assert _finding(report, "github_sync_status")["status"] == "drift"


def test_handoff_snapshot_older_than_head_is_drift(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    handoff = json.loads((root / "handoff.json").read_text(encoding="utf-8"))
    handoff["generated_at"] = "2026-12-01T00:00:00+00:00"
    (root / "handoff.json").write_text(json.dumps(handoff, ensure_ascii=False), encoding="utf-8")

    report = _audit(root)

    finding = _finding(report, "handoff_snapshot_freshness")
    assert finding["status"] == "drift"
    assert finding["observed"]["age_hours"] == 108.0


def test_ledger_evidence_binding_drift_is_detected(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    with (root / LEDGER).open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"record_type": "round", "round_id": "objective_999"}, ensure_ascii=False) + "\n")

    report = _audit(root)

    assert _finding(report, "ledger_evidence_binding")["status"] == "drift"


def test_safety_boundary_contradiction_is_drift(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    handoff = json.loads((root / "handoff.json").read_text(encoding="utf-8"))
    handoff["safety_boundary"]["real_input_authorized"] = True
    (root / "handoff.json").write_text(json.dumps(handoff, ensure_ascii=False), encoding="utf-8")

    report = _audit(root)

    assert _finding(report, "safety_boundary")["status"] == "drift"


def test_missing_handoff_is_blocked(tmp_path: Path) -> None:
    report = _audit(tmp_path)

    assert report["status"] == "blocked"
    assert resume.resume_exit_code(report) == 2
    assert _finding(report, "handoff_readable")["status"] == "blocked"


def test_unavailable_git_is_blocked_not_guessed(tmp_path: Path) -> None:
    root = _make_root(tmp_path)

    report = _audit(root, git_state={"available": False, "reason": "not a git repository"})

    assert _finding(report, "worktree_vs_handoff_process_state")["status"] == "blocked"
    assert resume.resume_exit_code(report) == 2


def test_audit_is_read_only(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    before = {path: _sha256(path) for path in sorted(root.rglob("*")) if path.is_file()}

    report = _audit(root)

    after = {path: _sha256(path) for path in sorted(root.rglob("*")) if path.is_file()}
    assert before == after
    assert report["read_only"] is True


def test_cli_exit_code_matches_report(tmp_path: Path, capsys) -> None:
    root = _make_root(tmp_path)
    out = tmp_path / "audit.json"

    exit_code = resume.main(["--root", str(root), "--out", str(out)])

    capsys.readouterr()
    assert exit_code in {0, 1, 2}
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["mode"] == "astralpilot_resume_state_audit"
    assert payload["exit_code"] == exit_code
