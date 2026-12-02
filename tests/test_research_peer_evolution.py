"""同类项目版本演进采集与研究审计的回归测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import research_peer_evolution as research


def _commit(index: int) -> dict:
    return {
        "sha": f"{index:040x}",
        "commit": {
            "committer": {"date": f"2026-11-{index + 1:02d}T00:00:00Z"},
            "message": f"change {index}",
        },
    }


def _write_bound_evidence(root: Path, repo_count: int = 3) -> tuple[Path, Path]:
    out_dir = root / "data/reports/peer"
    raw_dir = out_dir / "raw"
    findings_dir = out_dir / "findings"
    raw_dir.mkdir(parents=True)
    findings_dir.mkdir(parents=True)
    local_evidence = root / "local_validation.txt"
    local_evidence.write_text("1 passed\n", encoding="utf-8")
    repos = list(research.FINDING_FILES)[:repo_count]
    evidence_repos: dict = {}
    artifacts: list[dict] = []
    for repo_index, repo in enumerate(repos):
        eligible = [_commit(1), _commit(2)]
        selected = research.select_commits(eligible, research.DEFAULT_SEED)
        head_sha = f"{repo_index + 100:040x}"
        sampled = []
        for commit in selected:
            sampled.append({
                "sha": commit["sha"],
                "commit": commit,
                "pulls": [{"number": repo_index + 1, "body": "fixes #1"}],
                "discussions": [],
                "check_runs": {"check_runs": []},
                "status": {"statuses": []},
                "errors": {},
            })
        raw = {
            "repo": repo,
            "eligible_commits": eligible,
            "sampled_commits": sampled,
            "source_files": [{"path": "app.py", "excerpts": [{"line": 1, "code": "QThread"}]}],
        }
        raw_path = raw_dir / f"{repo_index}.json"
        research._write_json(raw_path, raw)
        raw_bytes = raw_path.read_bytes()
        raw_sha = research._sha256_bytes(raw_bytes)
        artifacts.append({
            "id": f"raw-{repo_index}",
            "path": raw_path.relative_to(out_dir).as_posix(),
            "sha256": raw_sha,
            "bytes": len(raw_bytes),
            "source": f"https://api.github.com/repos/{repo}",
            "collected_at": "2026-11-28T12:00:00Z",
            "environment": {"python": "3.12", "platform": "test"},
            "game_version": None,
            "labels": [repo],
            "annotator": "test",
            "processing": ["fixture"],
            "type": "project",
            "license": "GPL-3.0",
            "privacy": "public",
            "upload_allowed": True,
        })
        evidence_repos[repo] = {
            "raw_path": raw_path.relative_to(out_dir).as_posix(),
            "raw_sha256": raw_sha,
            "default_branch": "main",
            "head_sha": head_sha,
            "pushed_at": "2026-11-27T12:00:00Z",
            "archived": False,
            "license": "GPL-3.0",
            "eligible_count": len(eligible),
            "sampled_commits": [item["sha"] for item in selected],
            "source_files": ["app.py"],
            "errors": {},
        }
        finding = {
            "schema_version": 1,
            "repo": repo,
            "head_sha": head_sha,
            "default_branch": "main",
            "license": "GPL-3.0",
            "window": {
                "seed": research.DEFAULT_SEED,
                "sampled_commits": [item["sha"] for item in selected],
            },
            "reusable_implementations": [{
                "id": "bounded-log",
                "path": "app.py",
                "symbol": "flush",
                "problem": "log redraw storm",
                "adaptation": "clean-room bounded batch",
                "applicability": "Qt log page",
                "risk": "state drift",
                "alternative": "direct bounded model",
                "local_validation": {
                    "status": "observed",
                    "command": "python -m pytest tests/test_local.py",
                    "result": "1 passed",
                    "evidence": ["local_validation.txt"],
                },
            }],
            "pitfall_chains": [{
                "id": "log-batch",
                "status": "confirmed",
                "observation_object": "log flush",
                "failure": "UI stalls",
                "exposure_channel": ["pr"],
                "evidence": [{
                    "kind": "commit_diff",
                    "url": f"https://github.com/{repo}/commit/{selected[0]['sha']}",
                    "sha": selected[0]["sha"],
                    "path": "app.py",
                    "line": 1,
                    "excerpt": "batch append before repaint",
                }],
                "root_cause": "one repaint per record",
                "fix": "bounded batch",
                "added_tests": [],
                "recurrence": {"count": 0},
                "implication": "test bounded updates",
                "avoid": "unbounded signal per record",
                "inherit": "batch boundary",
                "local_tests": ["tests/test_local.py"],
            }],
            "releases": [],
            "unresolved_risks": [],
            "conclusions": {"direct_reuse": [], "ideas_only": ["bounded-log"], "not_recommended": []},
        }
        research._write_json(findings_dir / research.FINDING_FILES[repo], finding)
    evidence = {
        "schema_version": 1,
        "artifact_id": "test-peer-evidence",
        "mode": "github_peer_evolution_evidence",
        "source_kind": "project_material",
        "material_type": "project",
        "created_at": "2026-11-28T12:00:00Z",
        "window": {
            "start": research.DEFAULT_START,
            "end": research.DEFAULT_END,
            "seed": research.DEFAULT_SEED,
            "limit": 20,
            "algorithm": "test",
        },
        "collector": {"script": "test", "command": "test", "python": "3.12", "platform": "test"},
        "repositories": evidence_repos,
        "safety": {
            "game_window_connected": False,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
        },
    }
    evidence_path = out_dir / "evidence.json"
    research._write_json(evidence_path, evidence)
    evidence_bytes = evidence_path.read_bytes()
    artifacts.append({
        "id": "test-peer-evidence",
        "path": "evidence.json",
        "sha256": research._sha256_bytes(evidence_bytes),
        "bytes": len(evidence_bytes),
        "source": "local-collector",
        "collected_at": "2026-11-28T12:00:00Z",
        "environment": {"python": "3.12", "platform": "test"},
        "game_version": None,
        "labels": ["test"],
        "annotator": "test",
        "processing": ["fixture"],
        "type": "project",
        "license": "per-repository",
        "privacy": "public",
        "upload_allowed": True,
    })
    research._write_json(out_dir / "manifest.json", {"schema_version": 1, "artifacts": artifacts})
    return evidence_path, findings_dir


def _audit(root: Path, evidence_path: Path, findings_dir: Path) -> dict:
    return research.audit_research(
        root,
        evidence_path=evidence_path,
        findings_dir=findings_dir,
        out_path=evidence_path.parent / "audit.json",
    )


def test_select_commits_is_deterministic_and_bounded() -> None:
    commits = [_commit(index) for index in range(30)]

    first = research.select_commits(commits, 20261128)
    second = research.select_commits(list(reversed(commits)), 20261128)

    assert [item["sha"] for item in first] == [item["sha"] for item in second]
    assert len(first) == 20
    assert len({item["sha"] for item in first}) == 20


def test_paginated_gh_output_is_parsed(monkeypatch) -> None:
    class Result:
        returncode = 0
        stdout = '[{"sha":"a"}]\n[{"sha":"b"}]'
        stderr = ""

    monkeypatch.setattr(research.subprocess, "run", lambda *args, **kwargs: Result())

    assert research._gh(["repos/example/project/commits"], paginate=True) == [{"sha": "a"}, {"sha": "b"}]


def test_complete_bound_research_passes(tmp_path: Path) -> None:
    evidence_path, findings_dir = _write_bound_evidence(tmp_path)

    report = _audit(tmp_path, evidence_path, findings_dir)

    assert report["passed"] is True
    assert report["summary"]["repositories"] == 3
    assert report["summary"]["pitfall_chains"]["confirmed"] == 3
    assert report["summary"]["observed_local_validations"] == 3


def test_read_only_audit_does_not_write_report(tmp_path: Path) -> None:
    evidence_path, findings_dir = _write_bound_evidence(tmp_path)
    output = evidence_path.parent / "audit.json"
    output.write_text("frozen\n", encoding="utf-8")

    report = research.audit_research(
        tmp_path,
        evidence_path=evidence_path,
        findings_dir=findings_dir,
        out_path=output,
        write_report=False,
    )

    assert report["passed"] is True
    assert output.read_text(encoding="utf-8") == "frozen\n"


def test_tampered_raw_artifact_fails_closed(tmp_path: Path) -> None:
    evidence_path, findings_dir = _write_bound_evidence(tmp_path)
    raw_path = next((evidence_path.parent / "raw").glob("*.json"))
    raw_path.write_text(raw_path.read_text(encoding="utf-8") + " ", encoding="utf-8")

    report = _audit(tmp_path, evidence_path, findings_dir)

    assert report["passed"] is False
    assert any(check["id"] == "manifest_integrity" and check["errors"] for check in report["checks"])


def test_commit_message_only_is_not_confirmed(tmp_path: Path) -> None:
    evidence_path, findings_dir = _write_bound_evidence(tmp_path)
    finding_path = findings_dir / research.FINDING_FILES["moesnow/March7thAssistant"]
    finding = json.loads(finding_path.read_text(encoding="utf-8"))
    chain = finding["pitfall_chains"][0]
    chain["exposure_channel"] = []
    chain["evidence"][0]["kind"] = "commit_message"
    finding_path.write_text(json.dumps(finding), encoding="utf-8")

    report = _audit(tmp_path, evidence_path, findings_dir)

    assert report["passed"] is False
    check = next(item for item in report["checks"] if item["id"] == "confirmed_pitfall_chains")
    assert any("exposure channel" in error for error in check["errors"])
    assert any("support" in error for error in check["errors"])


def test_inaccessible_pr_and_ci_fails_closed(tmp_path: Path) -> None:
    evidence_path, findings_dir = _write_bound_evidence(tmp_path)
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    repo = "moesnow/March7thAssistant"
    raw_path = evidence_path.parent / evidence["repositories"][repo]["raw_path"]
    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    for commit in raw["sampled_commits"]:
        commit["pulls"] = []
        commit["check_runs"] = {}
        commit["status"] = {}
        commit["errors"] = {"pulls": "HTTP 403"}
    raw_path.write_text(json.dumps(raw), encoding="utf-8")

    report = _audit(tmp_path, evidence_path, findings_dir)

    assert report["passed"] is False
    assert any(check["id"] == "external_evidence_access" and check["errors"] for check in report["checks"])


def test_archived_repository_is_rejected(tmp_path: Path) -> None:
    evidence_path, findings_dir = _write_bound_evidence(tmp_path)
    evidence_path.write_text(
        evidence_path.read_text(encoding="utf-8").replace('"archived": false', '"archived": true', 1),
        encoding="utf-8",
    )

    report = _audit(tmp_path, evidence_path, findings_dir)

    assert report["passed"] is False
    assert any(check["id"] == "repository_activity" and check["errors"] for check in report["checks"])


def test_copyleft_direct_code_reuse_is_rejected(tmp_path: Path) -> None:
    evidence_path, findings_dir = _write_bound_evidence(tmp_path)
    finding_path = findings_dir / research.FINDING_FILES["moesnow/March7thAssistant"]
    finding = json.loads(finding_path.read_text(encoding="utf-8"))
    finding["conclusions"]["direct_reuse"] = ["bounded-log"]
    finding_path.write_text(json.dumps(finding), encoding="utf-8")

    report = _audit(tmp_path, evidence_path, findings_dir)

    assert report["passed"] is False
    assert any(check["id"] == "license_boundary" and check["errors"] for check in report["checks"])


def _exclude_zero_commit_repo(tmp_path: Path, evidence_path: Path) -> None:
    repo = "OneDragon-Anything/StarRailOneDragon"
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    summary = evidence["repositories"][repo]
    raw_path = evidence_path.parent / summary["raw_path"]
    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    raw["eligible_commits"] = []
    raw["sampled_commits"] = []
    research._write_json(raw_path, raw)
    summary["eligible_count"] = 0
    summary["sampled_commits"] = []
    summary["raw_sha256"] = research._sha256_bytes(raw_path.read_bytes())
    research._write_json(evidence_path, evidence)

    manifest_path = evidence_path.parent / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for artifact in manifest["artifacts"]:
        if artifact.get("path") == summary["raw_path"]:
            artifact["sha256"] = summary["raw_sha256"]
        elif artifact.get("path") == "evidence.json":
            artifact["sha256"] = research._sha256_bytes(evidence_path.read_bytes())
    research._write_json(manifest_path, manifest)
    (evidence_path.parent / "findings" / research.FINDING_FILES[repo]).unlink()
    research._write_json(evidence_path.parent / "exclusions.json", {
        "schema_version": 1,
        "mode": "peer_evolution_exclusions",
        "exclusions": [{
            "repo": repo,
            "status": "excluded_unverified",
            "reason": "zero commits in fixed window",
            "raw_path": summary["raw_path"],
            "raw_sha256": summary["raw_sha256"],
        }],
    })


def test_zero_commit_repository_can_be_explicitly_excluded(tmp_path: Path) -> None:
    evidence_path, findings_dir = _write_bound_evidence(tmp_path, repo_count=4)
    _exclude_zero_commit_repo(tmp_path, evidence_path)

    report = _audit(tmp_path, evidence_path, findings_dir)

    assert report["passed"] is True
    assert report["summary"]["active_repositories"] == 3
    assert report["summary"]["excluded_repositories"] == ["OneDragon-Anything/StarRailOneDragon"]


def test_nonzero_commit_repository_cannot_be_excluded(tmp_path: Path) -> None:
    evidence_path, findings_dir = _write_bound_evidence(tmp_path, repo_count=4)
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    repo = "OneDragon-Anything/StarRailOneDragon"
    summary = evidence["repositories"][repo]
    research._write_json(evidence_path.parent / "exclusions.json", {
        "schema_version": 1,
        "mode": "peer_evolution_exclusions",
        "exclusions": [{
            "repo": repo,
            "status": "excluded_unverified",
            "reason": "invalid exclusion",
            "raw_path": summary["raw_path"],
            "raw_sha256": summary["raw_sha256"],
        }],
    })

    report = _audit(tmp_path, evidence_path, findings_dir)

    assert report["passed"] is False
    check = next(item for item in report["checks"] if item["id"] == "exclusion_boundary")
    assert any("only zero-commit" in error for error in check["errors"])

@pytest.mark.parametrize("field", ["root_cause", "fix", "local_tests"])
def test_incomplete_confirmed_chain_is_rejected(tmp_path: Path, field: str) -> None:
    evidence_path, findings_dir = _write_bound_evidence(tmp_path)
    finding_path = findings_dir / research.FINDING_FILES["moesnow/March7thAssistant"]
    finding = json.loads(finding_path.read_text(encoding="utf-8"))
    finding["pitfall_chains"][0][field] = [] if field == "local_tests" else ""
    finding_path.write_text(json.dumps(finding), encoding="utf-8")

    report = _audit(tmp_path, evidence_path, findings_dir)

    assert report["passed"] is False
    assert any(check["id"] == "confirmed_pitfall_chains" and check["errors"] for check in report["checks"])
