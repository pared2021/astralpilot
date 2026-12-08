"""受控交接生成与校验的回归测试。"""

from __future__ import annotations

import json
import shlex
from pathlib import Path

import pytest

from scripts import audit_objective_rounds as round_auditor
from scripts import handoff
from scripts.audit_objective_completion import PROCESS_CHECK_IDS, REQUIRED_CHECK_IDS


def _write_fixture(root: Path, *, peer_status: str = "partial") -> tuple[Path, Path]:
    for relative in ("astralpilot", "scripts", "tests", "data/reports/objective_completion_audit", "data/reports/handoff"):
        (root / relative).mkdir(parents=True, exist_ok=True)
    (root / "astralpilot/example.py").write_text("VALUE = 1\n", encoding="utf-8")
    (root / "astralpilot/perception/uinet").mkdir(parents=True, exist_ok=True)
    (root / "astralpilot/perception/uinet/infer.py").write_text("# fixture\n", encoding="utf-8")
    (root / "scripts/handoff.py").write_text("# fixture\n", encoding="utf-8")
    (root / "scripts/preflight_user_screenshot_batch.py").write_text("# fixture\n", encoding="utf-8")
    (root / "scripts/import_user_screenshots.py").write_text("# fixture\n", encoding="utf-8")
    (root / "scripts/audit_objective_completion.py").write_text("# fixture\n", encoding="utf-8")
    (root / "scripts/audit_objective_rounds.py").write_text("# fixture\n", encoding="utf-8")
    (root / "scripts/evaluate_real_samples.py").write_text("# fixture\n", encoding="utf-8")
    (root / "tests/test_evaluate_real_samples.py").write_text("# fixture\n", encoding="utf-8")
    (root / "tests/test_cli_knn.py").write_text("# fixture\n", encoding="utf-8")
    (root / "tests/test_evaluate_user_screenshot_imports.py").write_text("# fixture\n", encoding="utf-8")
    pilot_dir = root / "data/reports/objective_nn_real_pilot"
    pilot_dir.mkdir(parents=True, exist_ok=True)
    for name, content in (
        ("evaluation.json", "{}\n"),
        ("evaluation.log", "fixture\n"),
        ("evaluation_contract_fixed.json", "{}\n"),
        ("evaluation_contract_fixed.log", "fixture\n"),
        ("evaluation_review_fixed.json", "{}\n"),
        ("evaluation_review_fixed.log", "fixture\n"),
        ("evaluation_identity_final.json", "{}\n"),
        ("evaluation_identity_final.log", "fixture\n"),
        ("evaluation_independent_final.json", "{}\n"),
        ("evaluation_independent_final.log", "fixture\n"),
        ("pilot_independent_revalidation.log", "fixture\n"),
        ("evaluation_trusted_final.json", "{}\n"),
        ("evaluation_trusted_final.log", "fixture\n"),
        ("pilot_trusted_revalidation.log", "fixture\n"),
        ("evaluation_snapshot_final.json", "{}\n"),
        ("evaluation_snapshot_final_after_script_fix.log", "fixture\n"),
        ("pilot_snapshot_revalidation.log", "fixture\n"),
        ("evaluation_hardened_final.json", "{}\n"),
        ("evaluation_hardened_final.log", "fixture\n"),
        ("pilot_hardened_revalidation.log", "fixture\n"),
    ):
        (pilot_dir / name).write_text(content, encoding="utf-8")
    (root / "tests/test_audit_objective_rounds.py").write_text("# fixture\n", encoding="utf-8")
    (root / "data/reports/handoff/independent_validation_round_ledger.md").write_text("# fixture\n", encoding="utf-8")
    (root / "data/reports/handoff/independent_validation_nn_metrics.md").write_text("# fixture\n", encoding="utf-8")
    (root / "data/reports/historical_iteration_manifest.json").write_text(json.dumps({
        "schema_version": 1,
        "mode": "historical_iteration_preservation_manifest",
        "files": [],
    }), encoding="utf-8")
    (root / "assets").mkdir(parents=True, exist_ok=True)
    (root / "assets/real_batch_manifest.example.json").write_text("{}\n", encoding="utf-8")
    (root / "tests/conftest.py").write_text("# fixture\n", encoding="utf-8")
    (root / "tests/test_preflight_user_screenshot_batch.py").write_text("# fixture\n", encoding="utf-8")
    (root / "tests/test_import_user_screenshots.py").write_text("# fixture\n", encoding="utf-8")
    (root / "tests/test_handoff.py").write_text("# fixture\n", encoding="utf-8")
    (root / "tests/test_objective_completion_audit.py").write_text("# fixture\n", encoding="utf-8")
    (root / "tests/test_cli_info.py").write_text("# fixture\n", encoding="utf-8")
    (root / "tests/test_window_matching.py").write_text("# fixture\n", encoding="utf-8")
    (root / "tests/test_experience_readonly.py").write_text("# fixture\n", encoding="utf-8")
    (root / "tests/test_example.py").write_text("def test_example():\n    assert True\n", encoding="utf-8")
    objective_source = Path(__file__).resolve().parents[1] / "data/reports/handoff/original_objective_v2.txt"
    objective_path = root / "data/reports/handoff/original_objective_v2.txt"
    objective_path.write_text(objective_source.read_text(encoding="utf-8"), encoding="utf-8")
    preflight_log = root / "data/reports/handoff/github_preflight_fixture.log"
    preflight_log.write_text("fixture preflight\n", encoding="utf-8")
    (root / "github_sync.json").write_text(json.dumps({
        "schema_version": 1,
        "mode": "astralpilot_github_sync",
        "status": "not_configured",
        "repository_url": None,
        "owner": None,
        "repo": None,
        "visibility": None,
        "remote": None,
        "branch": None,
        "last_successful_commit_sha": None,
        "pending_files": [],
        "failure_reason": "fixture: repository creation not authorized",
        "recovery_requires_sync": True,
        "updated_at": "2026-11-30T00:00:00Z",
        "authorization": {
            "user_confirmed": False,
            "confirmed_at": None,
            "account": None,
            "repository_name": None,
            "visibility": None,
            "description": None,
            "license": None,
            "default_branch": None,
            "non_code_upload_allowed": False,
            "confirmation_evidence": None,
        },
        "preflight": {
            "checked_at": "2026-11-30T00:00:00Z",
            "gh_available": True,
            "gh_authenticated": True,
            "gh_account": "fixture",
            "git_repository": False,
            "git_remote_present": False,
            "gitignore_exists": True,
            "license_exists": True,
            "log_path": "data/reports/handoff/github_preflight_fixture.log",
            "log_sha256": handoff._sha256(preflight_log),
        },
        "last_push": None,
        "failure_history": [],
        "consecutive_failure_count": 0,
        "auto_sync_paused": False,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    round_code = root / "astralpilot/example.py"
    round_test = root / "tests/test_example.py"
    round_log = root / "data/reports/round_fixture.log"
    round_log.write_text("1 passed\n", encoding="utf-8")
    round_report = root / "data/reports/handoff/round_fixture.md"
    round_report.write_text("""【本轮任务】
测试轮次。

【步骤1：编码实现】
技术选型：标准库。最小基线：JSONL。依赖：不新增依赖。
命令：
```bash
python -m pytest
```
预期：通过。外部成功判据：通过。外部失败判据：失败。

【步骤2：运行验证】
实测：1 passed；SHA-256 已绑定。独立验证：冻结负对照。

【步骤3：结果自评】
本轮评分：**9/10**。功能跑通：9/10。稳定性：9/10。可复用性：9/10。错误闭环：9/10。

【步骤4：修正迭代（未跑通则必填）】
根因：无；未淘汰方案。

【本轮最终结果】
本轮通过。总目标未完成。
""", encoding="utf-8")
    historical_manifest = root / "data/reports/historical_iteration_manifest.json"
    round_ledger = root / "data/reports/objective_rounds.jsonl"
    round_records = [
        {
            "record_type": "meta",
            "schema_version": 1,
            "objective_path": "data/reports/handoff/original_objective_v2.txt",
            "objective_sha256": handoff._sha256(objective_path),
            "scope": "rounds_started_after_objective_registration",
            "historical_iteration_policy": "preserved_out_of_scope",
            "historical_manifest_path": "data/reports/historical_iteration_manifest.json",
            "historical_manifest_sha256": handoff._sha256(historical_manifest),
        },
        {
            "record_type": "round",
            "round_id": "fixture_001",
            "sequence": 1,
            "title": "fixture round",
            "artifact_hash_policy": "required",
            "report_path": "data/reports/handoff/round_fixture.md",
            "report_sha256": handoff._sha256(round_report),
            "result": "passed",
            "reproducible_improvement": True,
            "failure_root": None,
            "elimination_record_path": None,
            "artifacts": [
                {"path": "astralpilot/example.py", "role": "code", "sha256": handoff._sha256(round_code)},
                {"path": "tests/test_example.py", "role": "test", "sha256": handoff._sha256(round_test)},
                {"path": "data/reports/round_fixture.log", "role": "log", "sha256": handoff._sha256(round_log)},
            ],
        },
    ]
    round_ledger.write_text("".join(json.dumps(item) + "\n" for item in round_records), encoding="utf-8")
    round_auditor.audit_objective_rounds(root, out_path=root / "data/reports/objective_round_audit.json")
    evidence_path = root / "evidence.txt"
    evidence_path.write_text("full regression passed\n", encoding="utf-8")
    pytest_log = root / "data/reports/objective_completion_audit/pytest.log"
    pytest_log.write_text("1 passed\n", encoding="utf-8")
    checks = []
    for check_id in REQUIRED_CHECK_IDS:
        status = "passed"
        if check_id == "peer_evolution_pitfalls":
            status = peer_status
        elif check_id == "real_independent_corpus":
            status = "failed"
        elif check_id == "real_task_closure":
            status = "blocked_by_learning_first"
        elif check_id == "github_sync":
            status = "blocked_by_authorization"
        checks.append({
            "id": check_id,
            "requirement": check_id,
            "status": status,
            "blocking": status != "passed",
            "evidence": [],
            "details": (
                {"round_audit_status": "passed"} if check_id in PROCESS_CHECK_IDS
                else {"status": "not_configured"} if check_id == "github_sync"
                else {}
            ),
        })
    regression = next(item for item in checks if item["id"] == "full_regression")
    regression["evidence"] = [{"path": str(pytest_log), "exists": True}]
    if peer_status == "passed":
        research_dir = root / "data/reports/iteration203_peer_evolution"
        research_dir.mkdir(parents=True, exist_ok=True)
        (research_dir / "research_audit.json").write_text(json.dumps({
            "status": "passed",
            "passed": True,
            "summary": {"confirmed_pitfall_chains": 3},
        }), encoding="utf-8")
        (root / "docs").mkdir(parents=True, exist_ok=True)
        (root / "docs/RESEARCH.md").write_text("# research fixture\n", encoding="utf-8")
    report_path = root / "data/reports/objective_completion_audit/report.json"
    report = {
        "schema_version": 1,
        "mode": "objective_completion_audit",
        "status": "not_complete",
        "complete": False,
        "summary": {
            "checks_total": len(checks),
            "passed": sum(item["status"] == "passed" for item in checks),
            "partial": sum(item["status"] == "partial" for item in checks),
            "failed": sum(item["status"] == "failed" for item in checks),
            "blocked": sum(str(item["status"]).startswith("blocked") for item in checks),
            "unverified": 0,
        },
        "blocking_items": [item["id"] for item in checks if item["status"] != "passed"],
        "checklist": checks,
    }
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    run_path = report_path.parent / "run.json"
    run_path.write_text(json.dumps({
        "schema_version": 1,
        "status": "not_complete",
        "exit_code": 1,
        "report_sha256": handoff._sha256(report_path),
        "command": ["python", "scripts/audit_objective_completion.py", "--run-tests"],
        "pytest_log": {"path": str(pytest_log), "exists": True},
    }), encoding="utf-8")
    return report_path, objective_path


def test_build_and_verify_roundtrip(tmp_path: Path) -> None:
    audit_path, objective_path = _write_fixture(tmp_path)

    built = handoff.build_handoff(
        tmp_path,
        audit_path=audit_path,
        objective_path=objective_path,
        out_path=tmp_path / "handoff.json",
        summary_path=tmp_path / "HANDOFF.md",
    )
    validation = handoff.verify_handoff(
        tmp_path,
        handoff_path=tmp_path / "handoff.json",
        out_path=tmp_path / "validation.json",
    )

    assert built["final_audit"]["status"] == "not_complete"
    assert built["objective"] == objective_path.read_text(encoding="utf-8")
    assert built["research"]["findings_status"] == "incomplete"
    assert built["next_minimal_action"]["id"] == "confirm_github_repository_configuration"
    assert (tmp_path / "HANDOFF.md").is_file()
    assert validation["passed"] is True
    assert validation["evidence_files_verified"] == len(built["evidence_files"])
    assert validation["source_tree_recomputed"] is True
    roles = {item["role"] for item in built["evidence_files"]}
    assert set(handoff.REQUIRED_EVIDENCE_ROLES) <= roles


def test_custom_audit_name_uses_matching_run_metadata(tmp_path: Path) -> None:
    audit_path, objective_path = _write_fixture(tmp_path)
    custom_report = audit_path.with_name("report.custom.json")
    custom_report.write_bytes(audit_path.read_bytes())
    custom_run = custom_report.with_name("run.report.custom.json")
    run_payload = json.loads((audit_path.parent / "run.json").read_text(encoding="utf-8"))
    run_payload["report_path"] = str(custom_report)
    run_payload["report_sha256"] = handoff._sha256(custom_report)
    custom_run.write_text(json.dumps(run_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    built = handoff.build_handoff(
        tmp_path,
        audit_path=custom_report,
        objective_path=objective_path,
        out_path=tmp_path / "handoff.json",
        summary_path=tmp_path / "HANDOFF.md",
    )

    assert built["final_audit"]["run_path"] == "data/reports/objective_completion_audit/run.report.custom.json"
    assert handoff.verify_handoff(tmp_path, handoff_path=tmp_path / "handoff.json")["passed"] is True


def test_recovery_commands_are_shell_portable(tmp_path: Path) -> None:
    root = tmp_path / "project with spaces"
    audit_path, objective_path = _write_fixture(root)
    output = root / "handoff.json"

    built = handoff.build_handoff(
        root,
        audit_path=audit_path,
        objective_path=objective_path,
        out_path=output,
        summary_path=root / "HANDOFF.md",
    )

    command = built["recovery"]["verify_command"]
    assert "\\" not in command
    assert shlex.split(command) == [
        "python",
        (root / "scripts/handoff.py").as_posix(),
        "verify",
        "--root",
        root.as_posix(),
        "--handoff",
        output.as_posix(),
        "--run-smoke",
    ]
    assert command in (root / "HANDOFF.md").read_text(encoding="utf-8")
    assert built["next_minimal_action"]["command"] == "gh auth status"
    assert "\\" not in built["next_minimal_action"]["command"]
    assert built["recovery"]["read_first"] == ["github_sync.json", "handoff.json"]
    assert built["recovery"]["sync_first"] is True


def test_tampered_evidence_fails_closed(tmp_path: Path) -> None:
    audit_path, objective_path = _write_fixture(tmp_path)
    handoff.build_handoff(
        tmp_path,
        audit_path=audit_path,
        objective_path=objective_path,
        out_path=tmp_path / "handoff.json",
        summary_path=tmp_path / "HANDOFF.md",
    )
    (tmp_path / "data/reports/objective_completion_audit/pytest.log").write_text("tampered\n", encoding="utf-8")

    validation = handoff.verify_handoff(
        tmp_path,
        handoff_path=tmp_path / "handoff.json",
        out_path=tmp_path / "validation.json",
    )

    assert validation["passed"] is False
    assert any("hash mismatch" in error for error in validation["errors"])


def test_tampered_source_tree_fails_closed(tmp_path: Path) -> None:
    audit_path, objective_path = _write_fixture(tmp_path)
    handoff.build_handoff(
        tmp_path,
        audit_path=audit_path,
        objective_path=objective_path,
        out_path=tmp_path / "handoff.json",
        summary_path=tmp_path / "HANDOFF.md",
    )
    (tmp_path / "astralpilot/example.py").write_text("VALUE = 2\n", encoding="utf-8")

    validation = handoff.verify_handoff(
        tmp_path,
        handoff_path=tmp_path / "handoff.json",
        out_path=tmp_path / "validation.json",
    )

    assert validation["passed"] is False
    assert "source tree hash mismatch" in validation["errors"]


def test_missing_safety_boundary_fails_closed(tmp_path: Path) -> None:
    audit_path, objective_path = _write_fixture(tmp_path)
    handoff_path = tmp_path / "handoff.json"
    handoff.build_handoff(
        tmp_path,
        audit_path=audit_path,
        objective_path=objective_path,
        out_path=handoff_path,
        summary_path=tmp_path / "HANDOFF.md",
    )
    data = json.loads(handoff_path.read_text(encoding="utf-8"))
    data.pop("safety_boundary")
    handoff_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    validation = handoff.verify_handoff(
        tmp_path,
        handoff_path=handoff_path,
        out_path=tmp_path / "validation.json",
    )

    assert validation["passed"] is False
    assert "missing required field: safety_boundary" in validation["errors"]


def test_truncated_objective_is_rejected(tmp_path: Path) -> None:
    audit_path, objective_path = _write_fixture(tmp_path)
    handoff_path = tmp_path / "handoff.json"
    handoff.build_handoff(
        tmp_path,
        audit_path=audit_path,
        objective_path=objective_path,
        out_path=handoff_path,
        summary_path=tmp_path / "HANDOFF.md",
    )
    data = json.loads(handoff_path.read_text(encoding="utf-8"))
    data["objective"] = "只做每日任务"
    handoff_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    validation = handoff.verify_handoff(
        tmp_path,
        handoff_path=handoff_path,
        out_path=tmp_path / "validation.json",
    )

    assert validation["passed"] is False
    assert "original objective missing or truncated" in validation["errors"]


@pytest.mark.parametrize("relative", ["data/reports/objective_completion_audit/report.json", "data/reports/objective_completion_audit/run.json"])
def test_final_audit_binding_is_revalidated(tmp_path: Path, relative: str) -> None:
    audit_path, objective_path = _write_fixture(tmp_path)
    handoff_path = tmp_path / "handoff.json"
    handoff.build_handoff(
        tmp_path,
        audit_path=audit_path,
        objective_path=objective_path,
        out_path=handoff_path,
        summary_path=tmp_path / "HANDOFF.md",
    )
    path = tmp_path / relative
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    validation = handoff.verify_handoff(
        tmp_path,
        handoff_path=handoff_path,
        out_path=tmp_path / "validation.json",
    )

    assert validation["passed"] is False
    assert any("final audit" in error or "evidence hash mismatch" in error for error in validation["errors"])


@pytest.mark.parametrize("relative", list(handoff.REQUIRED_EVIDENCE_ROLES.values()))
def test_required_round_evidence_role_cannot_be_removed(tmp_path: Path, relative: str) -> None:
    audit_path, objective_path = _write_fixture(tmp_path)
    handoff_path = tmp_path / "handoff.json"
    handoff.build_handoff(
        tmp_path,
        audit_path=audit_path,
        objective_path=objective_path,
        out_path=handoff_path,
        summary_path=tmp_path / "HANDOFF.md",
    )
    data = json.loads(handoff_path.read_text(encoding="utf-8"))
    data["evidence_files"] = [item for item in data["evidence_files"] if item["path"] != relative]
    handoff_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    validation = handoff.verify_handoff(tmp_path, handoff_path=handoff_path, out_path=tmp_path / "validation.json")

    assert validation["passed"] is False
    assert any("required evidence role missing or mismatched" in error for error in validation["errors"])


def test_round_audit_is_recomputed_not_only_hash_checked(tmp_path: Path) -> None:
    audit_path, objective_path = _write_fixture(tmp_path)
    handoff_path = tmp_path / "handoff.json"
    handoff.build_handoff(
        tmp_path,
        audit_path=audit_path,
        objective_path=objective_path,
        out_path=handoff_path,
        summary_path=tmp_path / "HANDOFF.md",
    )
    ledger = tmp_path / "data/reports/objective_rounds.jsonl"
    ledger.write_text(ledger.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    data = json.loads(handoff_path.read_text(encoding="utf-8"))
    for item in data["evidence_files"]:
        if item["path"] == "data/reports/objective_rounds.jsonl":
            item["sha256"] = handoff._sha256(ledger)
    handoff_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    validation = handoff.verify_handoff(tmp_path, handoff_path=handoff_path, out_path=tmp_path / "validation.json")

    assert validation["passed"] is False
    assert any("objective round audit mismatch: ledger_sha256" in error for error in validation["errors"])


def test_completed_research_rejects_stale_next_action(tmp_path: Path) -> None:
    audit_path, objective_path = _write_fixture(tmp_path, peer_status="passed")
    handoff_path = tmp_path / "handoff.json"
    built = handoff.build_handoff(
        tmp_path,
        audit_path=audit_path,
        objective_path=objective_path,
        out_path=handoff_path,
        summary_path=tmp_path / "HANDOFF.md",
    )

    assert built["research"]["findings_status"] == "verified"
    assert built["next_minimal_action"]["id"] == "confirm_github_repository_configuration"
    data = json.loads(handoff_path.read_text(encoding="utf-8"))
    data["next_minimal_action"]["id"] = "complete_peer_evolution_findings"
    data["recovery"]["first_action_id"] = "complete_peer_evolution_findings"
    handoff_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    validation = handoff.verify_handoff(
        tmp_path,
        handoff_path=handoff_path,
        out_path=tmp_path / "validation.json",
    )

    assert validation["passed"] is False
    assert "next action repeats completed peer evolution research" in validation["errors"]


def test_verify_default_output_stays_inside_verified_root(tmp_path: Path) -> None:
    audit_path, objective_path = _write_fixture(tmp_path)
    handoff.build_handoff(
        tmp_path,
        audit_path=audit_path,
        objective_path=objective_path,
        out_path=tmp_path / "handoff.json",
        summary_path=tmp_path / "HANDOFF.md",
    )
    repo_validation = handoff.DEFAULT_VALIDATION
    before = repo_validation.read_bytes() if repo_validation.is_file() else None

    validation = handoff.verify_handoff(tmp_path, handoff_path=tmp_path / "handoff.json")

    expected = (tmp_path / "data/reports/handoff/validation.json").resolve()
    assert validation["passed"] is True
    assert validation["output_written"] is True
    assert validation["output_path"] == str(expected)
    assert expected.is_file()
    after = repo_validation.read_bytes() if repo_validation.is_file() else None
    assert after == before


def test_verify_rejects_output_inside_other_project_root(tmp_path: Path) -> None:
    audit_path, objective_path = _write_fixture(tmp_path)
    handoff.build_handoff(
        tmp_path,
        audit_path=audit_path,
        objective_path=objective_path,
        out_path=tmp_path / "handoff.json",
        summary_path=tmp_path / "HANDOFF.md",
    )
    repo_validation = handoff.DEFAULT_VALIDATION
    before = repo_validation.read_bytes() if repo_validation.is_file() else None

    validation = handoff.verify_handoff(
        tmp_path,
        handoff_path=tmp_path / "handoff.json",
        out_path=repo_validation,
    )

    assert validation["passed"] is False
    assert validation["output_written"] is False
    assert any("escapes verified root" in error for error in validation["errors"])
    after = repo_validation.read_bytes() if repo_validation.is_file() else None
    assert after == before
