"""干净克隆可复现性预检的确定性测试与负对照。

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

from scripts import audit_clean_clone_reproducibility as clean

LEDGER = "data/reports/objective_rounds.jsonl"
pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="需要 git 才能构造历史")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True)


def _init_repo(root: Path, autocrlf: str) -> None:
    _git(root, "init", "-q")
    _git(root, "config", "--local", "core.autocrlf", autocrlf)
    _git(root, "config", "--local", "user.name", "clean-clone-test")
    _git(root, "config", "--local", "user.email", "clean-clone@example.invalid")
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
    return clean.audit(root, ledger_path, round_ids)


def test_local_autocrlf_is_explicitly_set(tmp_path: Path) -> None:
    """回归护栏：若测试不再显式设置 --local core.autocrlf，就会受系统配置影响。"""
    _init_repo(tmp_path, "true")
    assert _local_autocrlf(tmp_path) == "true"
    other = tmp_path / "sub"
    other.mkdir()
    _init_repo(other, "false")
    assert _local_autocrlf(other) == "false"


def test_lf_binding_breaks_under_autocrlf_true(tmp_path: Path) -> None:
    _init_repo(tmp_path, "true")
    report = tmp_path / "report.md"
    report.write_bytes(b"line one\nline two\n")
    _commit(tmp_path, ["report.md"], "add report")
    ledger = _write_ledger(tmp_path, [_round("r1", 1, "report.md", _sha256(b"line one\nline two\n"))])

    result = _audit(tmp_path, ledger)

    finding = result["findings"][0]
    assert finding["classification"] == "eol_drift"
    assert finding["forced_lf_sha256"] == _sha256(b"line one\nline two\n")
    assert finding["checkout_sha256"] != finding["recorded_sha256"]
    assert result["eol_drift_paths"] == ["report.md"]


def test_crlf_binding_is_reproducible_under_autocrlf_true(tmp_path: Path) -> None:
    _init_repo(tmp_path, "true")
    report = tmp_path / "report.md"
    payload = b"line one\r\nline two\r\n"
    report.write_bytes(payload)
    _commit(tmp_path, ["report.md"], "add report")
    ledger = _write_ledger(tmp_path, [_round("r1", 1, "report.md", _sha256(payload))])

    result = _audit(tmp_path, ledger)

    assert result["findings"][0]["classification"] == "reproducible"
    assert result["classification_counts"]["reproducible"] == 1


def test_lf_binding_is_reproducible_under_autocrlf_false(tmp_path: Path) -> None:
    _init_repo(tmp_path, "false")
    report = tmp_path / "report.md"
    report.write_bytes(b"line one\nline two\n")
    _commit(tmp_path, ["report.md"], "add report")
    ledger = _write_ledger(tmp_path, [_round("r1", 1, "report.md", _sha256(b"line one\nline two\n"))])

    result = _audit(tmp_path, ledger)

    assert result["findings"][0]["classification"] == "reproducible"


def test_content_change_is_content_drift(tmp_path: Path) -> None:
    _init_repo(tmp_path, "false")
    report = tmp_path / "report.md"
    report.write_bytes(b"version one\n")
    _commit(tmp_path, ["report.md"], "add report")
    recorded = _sha256(b"version one\n")
    report.write_bytes(b"version two\n")
    _commit(tmp_path, ["report.md"], "change report")
    ledger = _write_ledger(tmp_path, [_round("r1", 1, "report.md", recorded)])

    result = _audit(tmp_path, ledger)

    finding = result["findings"][0]
    assert finding["classification"] == "content_drift"
    assert finding["forced_lf_sha256"] != recorded
    assert result["content_drift_paths"] == ["report.md"]


def test_untracked_path_is_not_in_head(tmp_path: Path) -> None:
    _init_repo(tmp_path, "false")
    (tmp_path / "keep.txt").write_bytes(b"keep\n")
    _commit(tmp_path, ["keep.txt"], "add keep")
    (tmp_path / "local_only.md").write_bytes(b"local only\n")
    ledger = _write_ledger(tmp_path, [_round("r1", 1, "local_only.md", _sha256(b"local only\n"))])

    result = _audit(tmp_path, ledger)

    assert result["findings"][0]["classification"] == "not_in_head"
    assert result["not_in_head_paths"] == ["local_only.md"]


def test_gitignored_path_is_not_in_head(tmp_path: Path) -> None:
    _init_repo(tmp_path, "false")
    (tmp_path / ".gitignore").write_text("evidence/\n", encoding="utf-8")
    _commit(tmp_path, [".gitignore"], "ignore evidence")
    evidence = tmp_path / "evidence" / "gate.md"
    evidence.parent.mkdir(parents=True, exist_ok=True)
    evidence.write_bytes(b"gate note\n")
    ledger = _write_ledger(tmp_path, [_round("r1", 1, "evidence/gate.md", _sha256(b"gate note\n"))])

    result = _audit(tmp_path, ledger)

    assert result["findings"][0]["classification"] == "not_in_head"


def test_deleted_worktree_file_is_still_evaluated_from_head(tmp_path: Path) -> None:
    _init_repo(tmp_path, "false")
    report = tmp_path / "report.md"
    report.write_bytes(b"committed bytes\n")
    _commit(tmp_path, ["report.md"], "add report")
    recorded = _sha256(b"committed bytes\n")
    report.unlink()
    ledger = _write_ledger(tmp_path, [_round("r1", 1, "report.md", recorded)])

    result = _audit(tmp_path, ledger)

    finding = result["findings"][0]
    assert finding["classification"] == "reproducible"
    assert finding["worktree_sha256"] is None
    assert finding["worktree_matches_recorded"] is False


def test_bindings_are_deduped_by_path_and_recorded_hash(tmp_path: Path) -> None:
    _init_repo(tmp_path, "false")
    report = tmp_path / "report.md"
    report.write_bytes(b"shared bytes\n")
    _commit(tmp_path, ["report.md"], "add report")
    digest = _sha256(b"shared bytes\n")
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
    objective.write_bytes("目标：每日、主线、宝箱、锄大地。\n".encode("utf-8"))
    report = tmp_path / "report.md"
    report.write_bytes(b"report\n")
    _commit(tmp_path, ["objective.txt", "report.md"], "add files")
    meta = {
        "record_type": "meta",
        "schema_version": 1,
        "objective_path": "objective.txt",
        "objective_sha256": _sha256("目标：每日、主线、宝箱、锄大地。\n".encode("utf-8")),
        "scope": "rounds_started_after_objective_registration",
    }
    ledger = _write_ledger(tmp_path, [_round("r1", 1, "report.md", _sha256(b"report\n"))], meta=meta)

    result = _audit(tmp_path, ledger)

    roles = {item["role"]: item["classification"] for item in result["findings"]}
    assert roles == {"objective": "reproducible", "report": "reproducible"}
    assert result["findings"][0]["round_ids"] == ["meta"]


def test_round_filter_limits_scope(tmp_path: Path) -> None:
    _init_repo(tmp_path, "false")
    for name in ("a.md", "b.md"):
        (tmp_path / name).write_bytes(name.encode("utf-8"))
    _commit(tmp_path, ["a.md", "b.md"], "add reports")
    ledger = _write_ledger(tmp_path, [
        _round("r1", 1, "a.md", _sha256(b"a.md")),
        _round("r2", 2, "b.md", _sha256(b"b.md")),
    ])

    result = _audit(tmp_path, ledger, ["r2"])

    assert result["unique_bindings"] == 1
    assert result["findings"][0]["path"] == "b.md"


def test_path_escape_is_blocked(tmp_path: Path) -> None:
    _init_repo(tmp_path, "false")
    (tmp_path / "report.md").write_bytes(b"report\n")
    _commit(tmp_path, ["report.md"], "add report")
    ledger = _write_ledger(tmp_path, [_round("r1", 1, "../outside.md", _sha256(b"x"))])

    result = _audit(tmp_path, ledger)

    assert result["blocked_reasons"]
    assert result["findings"] == []


def test_main_exit_codes_and_out_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _init_repo(tmp_path, "false")
    report = tmp_path / "report.md"
    report.write_bytes(b"report\n")
    _commit(tmp_path, ["report.md"], "add report")
    clean_ledger = _write_ledger(tmp_path, [_round("r1", 1, "report.md", _sha256(b"report\n"))])
    out_path = tmp_path / "out" / "clean_clone.json"

    clean_code = clean.main(["--root", str(tmp_path), "--ledger", str(clean_ledger), "--out", str(out_path)])
    assert clean_code == 0
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    assert payload["classification_counts"]["reproducible"] == 1

    drift_ledger = _write_ledger(tmp_path, [_round("r1", 1, "report.md", _sha256(b"never existed"))])
    drift_code = clean.main(["--root", str(tmp_path), "--ledger", str(drift_ledger)])
    assert drift_code == 1

    missing_code = clean.main(["--root", str(tmp_path), "--ledger", str(tmp_path / "nope.jsonl")])
    assert missing_code == 2
    assert "blocked" in capsys.readouterr().out


def test_blocked_reason_takes_precedence(tmp_path: Path) -> None:
    _init_repo(tmp_path, "false")
    (tmp_path / "report.md").write_bytes(b"report\n")
    _commit(tmp_path, ["report.md"], "add report")
    ledger = _write_ledger(tmp_path, [
        _round("r1", 1, "report.md", _sha256(b"never existed")),
        _round("r2", 2, "../escape.md", _sha256(b"x")),
    ])

    code = clean.main(["--root", str(tmp_path), "--ledger", str(ledger)])

    assert code == 2
