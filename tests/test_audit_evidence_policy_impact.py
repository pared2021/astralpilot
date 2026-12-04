"""证据入库与换行策略影响评估的确定性测试与负对照。

每个用例都在临时目录构造真实 git 仓库，并显式设置 --local core.autocrlf；
不显式设置就会受被测机器的系统级配置影响，测试将失去确定性。
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from scripts import audit_evidence_policy_impact as impact

LEDGER = "data/reports/objective_rounds.jsonl"
pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="需要 git 才能构造历史")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True)


def _init_repo(root: Path, autocrlf: str) -> None:
    _git(root, "init", "-q")
    _git(root, "config", "--local", "core.autocrlf", autocrlf)
    _git(root, "config", "--local", "user.name", "policy-impact-test")
    _git(root, "config", "--local", "user.email", "policy-impact@example.invalid")
    _git(root, "config", "--local", "commit.gpgsign", "false")


def _local_autocrlf(root: Path) -> str:
    return subprocess.run(
        ["git", "-C", str(root), "config", "--local", "--get", "core.autocrlf"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def _commit(root: Path, paths: list[str], message: str) -> None:
    _git(root, "add", "--", *paths)
    _git(root, "commit", "-q", "-m", message)


def _write_ledger(root: Path, rounds: list[dict[str, Any]], meta: dict[str, Any] | None = None) -> Path:
    ledger_path = root / LEDGER
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    if meta is not None:
        lines.append(json.dumps(meta, ensure_ascii=False))
    lines.extend(json.dumps(item, ensure_ascii=False) for item in rounds)
    ledger_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return ledger_path


def _round(round_id: str, sequence: int, report_path: str, report_sha: str, artifacts: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "record_type": "round",
        "round_id": round_id,
        "sequence": sequence,
        "title": round_id,
        "artifact_hash_policy": "required",
        "report_path": report_path,
        "report_sha256": report_sha,
        "result": "passed",
        "reproducible_improvement": True,
        "failure_root": None,
        "elimination_record_path": None,
        "artifacts": artifacts or [],
    }


def _artifact(path: str, role: str, digest: str) -> dict[str, Any]:
    return {"path": path, "role": role, "sha256": digest}


def _audit(root: Path, ledger_path: Path, round_ids: list[str] | None = None) -> dict[str, Any]:
    return impact.audit(root, ledger_path, round_ids)


def test_local_autocrlf_is_explicitly_set(tmp_path: Path) -> None:
    _init_repo(tmp_path, "true")
    assert _local_autocrlf(tmp_path) == "true"
    other = tmp_path / "sub"
    other.mkdir()
    _init_repo(other, "false")
    assert _local_autocrlf(other) == "false"


def test_lf_recorded_binding_would_become_reproducible(tmp_path: Path) -> None:
    _init_repo(tmp_path, "true")
    report = tmp_path / "report.md"
    payload = b"line one\nline two\n"
    report.write_bytes(payload)
    _commit(tmp_path, ["report.md"], "add report")
    ledger = _write_ledger(tmp_path, [_round("r1", 1, "report.md", _sha256(payload))])

    result = _audit(tmp_path, ledger)

    assert result["findings"][0]["eol_lf_impact"] == "would_become_reproducible"
    assert result["eol_lf_impact_counts"]["would_become_reproducible"] == 1
    assert result["eol_lf_would_become_reproducible_paths"] == ["report.md"]


def test_crlf_recorded_binding_would_become_broken(tmp_path: Path) -> None:
    _init_repo(tmp_path, "true")
    report = tmp_path / "report.md"
    payload = b"line one\r\nline two\r\n"
    report.write_bytes(payload)
    _commit(tmp_path, ["report.md"], "add report")
    ledger = _write_ledger(tmp_path, [_round("r1", 1, "report.md", _sha256(payload))])

    result = _audit(tmp_path, ledger)

    assert result["findings"][0]["eol_lf_impact"] == "would_become_broken"
    assert result["eol_lf_would_become_broken_paths"] == ["report.md"]


def test_binary_binding_stays_reproducible(tmp_path: Path) -> None:
    _init_repo(tmp_path, "true")
    blob = tmp_path / "model.bin"
    payload = b"\x00\x01binary\x00payload\n"
    blob.write_bytes(payload)
    _commit(tmp_path, ["model.bin"], "add binary")
    ledger = _write_ledger(tmp_path, [_round("r1", 1, "model.bin", _sha256(payload))])

    result = _audit(tmp_path, ledger)

    assert result["findings"][0]["eol_lf_impact"] == "stays_reproducible"


def test_content_drift_binding_stays_broken(tmp_path: Path) -> None:
    _init_repo(tmp_path, "false")
    report = tmp_path / "report.md"
    report.write_bytes(b"version one\n")
    _commit(tmp_path, ["report.md"], "add report")
    recorded = _sha256(b"version one\n")
    report.write_bytes(b"version two\n")
    _commit(tmp_path, ["report.md"], "change report")
    ledger = _write_ledger(tmp_path, [_round("r1", 1, "report.md", recorded)])

    result = _audit(tmp_path, ledger)

    assert result["findings"][0]["eol_lf_impact"] == "stays_broken"


def test_ignored_path_is_attributed_to_rule(tmp_path: Path) -> None:
    _init_repo(tmp_path, "false")
    (tmp_path / ".gitignore").write_text("evidence/\n", encoding="utf-8")
    _commit(tmp_path, [".gitignore"], "ignore evidence")
    evidence = tmp_path / "evidence" / "gate.md"
    evidence.parent.mkdir(parents=True, exist_ok=True)
    evidence.write_bytes(b"gate note\n")
    ledger = _write_ledger(tmp_path, [_round("r1", 1, "evidence/gate.md", _sha256(b"gate note\n"))])

    result = _audit(tmp_path, ledger)

    finding = result["findings"][0]
    assert finding["eol_lf_impact"] == "not_in_head"
    assert finding["not_in_head_reason"] == "ignored_by_rule"
    assert ".gitignore" in finding["ignore_rule"]
    assert result["not_in_head_reason_counts"]["ignored_by_rule"] == 1


def test_untracked_not_ignored_group(tmp_path: Path) -> None:
    _init_repo(tmp_path, "false")
    (tmp_path / "keep.txt").write_bytes(b"keep\n")
    _commit(tmp_path, ["keep.txt"], "add keep")
    (tmp_path / "local.md").write_bytes(b"local\n")
    ledger = _write_ledger(tmp_path, [_round("r1", 1, "local.md", _sha256(b"local\n"))])

    result = _audit(tmp_path, ledger)

    assert result["findings"][0]["not_in_head_reason"] == "untracked_not_ignored"
    assert result["not_in_head_rules"][0]["rule"] == "NOT_IGNORED"


def test_missing_file_group(tmp_path: Path) -> None:
    _init_repo(tmp_path, "false")
    (tmp_path / "keep.txt").write_bytes(b"keep\n")
    _commit(tmp_path, ["keep.txt"], "add keep")
    ledger = _write_ledger(tmp_path, [_round("r1", 1, "gone.md", _sha256(b"x"))])

    result = _audit(tmp_path, ledger)

    finding = result["findings"][0]
    assert finding["not_in_head_reason"] == "missing_file"
    assert finding["worktree_exists"] is False
    assert result["not_in_head_rules"][0]["total_bytes"] == 0


def test_sizes_are_summed_per_rule(tmp_path: Path) -> None:
    _init_repo(tmp_path, "false")
    (tmp_path / ".gitignore").write_text("evidence/\n", encoding="utf-8")
    _commit(tmp_path, [".gitignore"], "ignore evidence")
    evidence = tmp_path / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "a.md").write_bytes(b"a" * 10)
    (evidence / "b.md").write_bytes(b"b" * 25)
    ledger = _write_ledger(tmp_path, [
        _round("r1", 1, "evidence/a.md", _sha256(b"a" * 10), [_artifact("evidence/b.md", "log", _sha256(b"b" * 25))]),
    ])

    result = _audit(tmp_path, ledger)

    rule = result["not_in_head_rules"][0]
    assert rule["bindings"] == 2
    assert rule["unique_paths"] == 2
    assert rule["total_bytes"] == 35


def test_bindings_are_deduped_by_path_and_hash(tmp_path: Path) -> None:
    _init_repo(tmp_path, "false")
    report = tmp_path / "report.md"
    report.write_bytes(b"shared\n")
    _commit(tmp_path, ["report.md"], "add report")
    digest = _sha256(b"shared\n")
    ledger = _write_ledger(tmp_path, [
        _round("r1", 1, "report.md", digest),
        _round("r2", 2, "report.md", digest),
    ])

    result = _audit(tmp_path, ledger)

    assert result["bindings_total"] == 2
    assert result["unique_bindings"] == 1
    assert result["findings"][0]["round_ids"] == ["r1", "r2"]


def test_meta_objective_binding_is_included(tmp_path: Path) -> None:
    _init_repo(tmp_path, "false")
    objective = tmp_path / "objective.txt"
    payload = "目标：每日、主线、宝箱、锄大地。\n".encode("utf-8")
    objective.write_bytes(payload)
    _commit(tmp_path, ["objective.txt"], "add objective")
    meta = {
        "record_type": "meta",
        "schema_version": 1,
        "objective_path": "objective.txt",
        "objective_sha256": _sha256(payload),
        "scope": "rounds_started_after_objective_registration",
    }
    ledger = _write_ledger(tmp_path, [_round("r1", 1, "report.md", _sha256(b"x"))], meta=meta)

    result = _audit(tmp_path, ledger)

    roles = {item["role"] for item in result["findings"]}
    assert "objective" in roles


def test_path_escape_is_blocked(tmp_path: Path) -> None:
    _init_repo(tmp_path, "false")
    (tmp_path / "report.md").write_bytes(b"report\n")
    _commit(tmp_path, ["report.md"], "add report")
    ledger = _write_ledger(tmp_path, [_round("r1", 1, "../outside.md", _sha256(b"x"))])

    result = _audit(tmp_path, ledger)

    assert result["blocked_reasons"]
    assert result["findings"] == []


def test_exit_code_flags_regression(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _init_repo(tmp_path, "true")
    report = tmp_path / "report.md"
    payload = b"crlf bytes\r\n"
    report.write_bytes(payload)
    _commit(tmp_path, ["report.md"], "add report")
    regress_ledger = _write_ledger(tmp_path, [_round("r1", 1, "report.md", _sha256(payload))])
    out_path = tmp_path / "out" / "impact.json"

    regress_code = impact.main(["--root", str(tmp_path), "--ledger", str(regress_ledger), "--out", str(out_path)])
    assert regress_code == 1
    assert out_path.is_file()

    safe_ledger = _write_ledger(tmp_path, [_round("r1", 1, "report.md", _sha256(b"never existed"))])
    safe_code = impact.main(["--root", str(tmp_path), "--ledger", str(safe_ledger)])
    assert safe_code == 0

    missing_code = impact.main(["--root", str(tmp_path), "--ledger", str(tmp_path / "nope.jsonl")])
    assert missing_code == 2
    assert "blocked" in capsys.readouterr().out


def test_blocked_reason_takes_precedence(tmp_path: Path) -> None:
    _init_repo(tmp_path, "true")
    report = tmp_path / "report.md"
    payload = b"crlf bytes\r\n"
    report.write_bytes(payload)
    _commit(tmp_path, ["report.md"], "add report")
    ledger = _write_ledger(tmp_path, [
        _round("r1", 1, "report.md", _sha256(payload)),
        _round("r2", 2, "../escape.md", _sha256(b"x")),
    ])

    code = impact.main(["--root", str(tmp_path), "--ledger", str(ledger)])

    assert code == 2
