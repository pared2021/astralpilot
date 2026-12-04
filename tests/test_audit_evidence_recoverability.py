"""证据漂移可恢复性判定器的确定性测试与负对照。

每个用例都在临时目录里构造一个真实的 git 仓库，不使用 mock 伪造 git 输出；
这样"可从历史恢复"与"不可恢复"的判定本身就是可复现的外部事实。
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from scripts import audit_evidence_recoverability as recover

LEDGER = "data/reports/objective_rounds.jsonl"
pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="需要 git 才能构造历史")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True)


def _init_repo(root: Path) -> None:
    _git(root, "init", "-q")
    _git(root, "config", "core.autocrlf", "false")
    _git(root, "config", "user.name", "recoverability-test")
    _git(root, "config", "user.email", "recoverability@example.invalid")
    _git(root, "config", "commit.gpgsign", "false")


def _commit(root: Path, paths: list[str], message: str) -> None:
    _git(root, "add", "--", *paths)
    _git(root, "commit", "-q", "-m", message)


def _write_ledger(root: Path, rounds: list[dict[str, Any]]) -> Path:
    ledger_path = root / LEDGER
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    meta = {
        "record_type": "meta",
        "schema_version": 1,
        "objective_path": "objective.txt",
        "objective_sha256": _sha256(b"objective"),
        "scope": "rounds_started_after_objective_registration",
    }
    lines = [json.dumps(meta, ensure_ascii=False)]
    lines.extend(json.dumps(item, ensure_ascii=False) for item in rounds)
    ledger_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return ledger_path


def _round(round_id: str, sequence: int, report_path: str, report_sha: str, artifacts: list[dict[str, Any]]) -> dict[str, Any]:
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
        "artifacts": artifacts,
    }


def _artifact(path: str, role: str, digest: str) -> dict[str, Any]:
    return {"path": path, "role": role, "sha256": digest}


def _audit(root: Path, ledger_path: Path, round_ids: list[str] | None = None) -> dict[str, Any]:
    return recover.audit(root, ledger_path, round_ids)


def test_intact_binding_is_not_investigated(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    report = tmp_path / "report.md"
    report.write_bytes(b"round report\n")
    _commit(tmp_path, ["report.md"], "add report")
    ledger = _write_ledger(tmp_path, [
        _round("r1", 1, "report.md", _sha256(b"round report\n"), []),
    ])

    result = _audit(tmp_path, ledger)

    assert result["drift_total"] == 0
    assert result["classification_counts"]["intact"] == 1
    finding = result["findings"][0]
    assert finding["classification"] == "intact"
    assert finding["revisions_checked"] == 0
    assert finding["tracked_in_git"] is None


def test_working_tree_change_is_recoverable_from_git(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    report = tmp_path / "report.md"
    report.write_bytes(b"original bytes\n")
    _commit(tmp_path, ["report.md"], "add report")
    recorded = _sha256(b"original bytes\n")
    report.write_bytes(b"silently edited after registration\n")
    ledger = _write_ledger(tmp_path, [_round("r1", 1, "report.md", recorded, [])])

    result = _audit(tmp_path, ledger)

    finding = result["findings"][0]
    assert finding["classification"] == "recoverable_from_git"
    assert finding["matched_revision"]
    assert finding["tracked_in_git"] is True
    assert result["unrecoverable_paths"] == []


def test_unknown_recorded_hash_is_unrecoverable(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    report = tmp_path / "report.md"
    report.write_bytes(b"current bytes\n")
    _commit(tmp_path, ["report.md"], "add report")
    ledger = _write_ledger(tmp_path, [
        _round("r1", 1, "report.md", _sha256(b"bytes that never existed"), []),
    ])

    result = _audit(tmp_path, ledger)

    finding = result["findings"][0]
    assert finding["classification"] == "unrecoverable"
    assert finding["matched_revision"] is None
    assert finding["matched_normalization"] is None
    assert result["unrecoverable_paths"] == ["report.md"]


def test_encoding_variant_is_recoverable_by_normalization(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    report = tmp_path / "report.md"
    report.write_bytes(b"line one\nline two\n")
    _commit(tmp_path, ["report.md"], "add report")
    recorded = _sha256(b"line one\r\nline two\r\n")
    ledger = _write_ledger(tmp_path, [_round("r1", 1, "report.md", recorded, [])])

    result = _audit(tmp_path, ledger)

    finding = result["findings"][0]
    assert finding["classification"] == "recoverable_by_normalization"
    assert finding["matched_normalization"] == "crlf"


def test_ignored_untracked_file_is_unrecoverable(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / ".gitignore").write_text("evidence/\n", encoding="utf-8")
    _commit(tmp_path, [".gitignore"], "ignore evidence dir")
    evidence = tmp_path / "evidence" / "gate.md"
    evidence.parent.mkdir(parents=True, exist_ok=True)
    evidence.write_bytes(b"gate note\n")
    ledger = _write_ledger(tmp_path, [
        _round("r1", 1, "evidence/gate.md", _sha256(b"a different gate note\n"), []),
    ])

    result = _audit(tmp_path, ledger)

    finding = result["findings"][0]
    assert finding["classification"] == "unrecoverable"
    assert finding["tracked_in_git"] is False
    assert finding["ignored_by_git"] is True


def test_missing_file_is_reported_as_missing(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "keep.txt").write_bytes(b"keep\n")
    _commit(tmp_path, ["keep.txt"], "add keep")
    ledger = _write_ledger(tmp_path, [
        _round("r1", 1, "gone.md", _sha256(b"whatever"), []),
    ])

    result = _audit(tmp_path, ledger)

    assert result["findings"][0]["classification"] == "missing_file"
    assert result["missing_paths"] == ["gone.md"]


def test_round_filter_limits_scope(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    for name in ("a.md", "b.md"):
        (tmp_path / name).write_bytes(name.encode("utf-8"))
    _commit(tmp_path, ["a.md", "b.md"], "add reports")
    ledger = _write_ledger(tmp_path, [
        _round("r1", 1, "a.md", _sha256(b"a.md"), []),
        _round("r2", 2, "b.md", _sha256(b"b.md"), []),
    ])

    result = _audit(tmp_path, ledger, ["r2"])

    assert result["rounds_scanned"] == 1
    assert [item["round_id"] for item in result["findings"]] == ["r2"]


def test_artifact_bindings_are_scanned(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "report.md").write_bytes(b"report\n")
    (tmp_path / "code.py").write_bytes(b"print(1)\n")
    _commit(tmp_path, ["report.md", "code.py"], "add files")
    ledger = _write_ledger(tmp_path, [
        _round(
            "r1",
            1,
            "report.md",
            _sha256(b"report\n"),
            [_artifact("code.py", "code", _sha256(b"print(2)\n"))],
        ),
    ])

    result = _audit(tmp_path, ledger)

    roles = {item["role"]: item["classification"] for item in result["findings"]}
    assert roles == {"report": "intact", "code": "unrecoverable"}
    assert result["bindings_scanned"] == 2


def test_path_escape_is_blocked(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "report.md").write_bytes(b"report\n")
    _commit(tmp_path, ["report.md"], "add report")
    ledger = _write_ledger(tmp_path, [
        _round("r1", 1, "../outside.md", _sha256(b"x"), []),
    ])

    result = _audit(tmp_path, ledger)

    assert result["blocked_reasons"]
    assert result["findings"] == []


def test_normalization_variants_are_the_documented_set() -> None:
    variants = recover._normalization_variants(b"a\r\nb\n")
    assert sorted(variants) == [
        "crlf",
        "lf",
        "raw",
        "strip_trailing_whitespace",
        "strip_trailing_whitespace_newline",
        "utf8_bom",
    ]


def test_main_exit_codes_and_out_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _init_repo(tmp_path)
    (tmp_path / "report.md").write_bytes(b"report\n")
    _commit(tmp_path, ["report.md"], "add report")
    clean_ledger = _write_ledger(tmp_path, [
        _round("r1", 1, "report.md", _sha256(b"report\n"), []),
    ])
    out_path = tmp_path / "out" / "recoverability.json"

    clean_code = recover.main([
        "--root", str(tmp_path),
        "--ledger", str(clean_ledger),
        "--out", str(out_path),
    ])
    assert clean_code == 0
    assert out_path.is_file()
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    assert payload["drift_total"] == 0

    drift_ledger = _write_ledger(tmp_path, [
        _round("r1", 1, "report.md", _sha256(b"never existed"), []),
    ])
    drift_code = recover.main([
        "--root", str(tmp_path),
        "--ledger", str(drift_ledger),
    ])
    assert drift_code == 1

    missing_code = recover.main([
        "--root", str(tmp_path),
        "--ledger", str(tmp_path / "nope.jsonl"),
    ])
    assert missing_code == 2
    captured = capsys.readouterr()
    assert "blocked" in captured.out


def test_blocked_reason_takes_precedence_over_drift(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "report.md").write_bytes(b"report\n")
    _commit(tmp_path, ["report.md"], "add report")
    ledger = _write_ledger(tmp_path, [
        _round("r1", 1, "report.md", _sha256(b"never existed"), []),
        _round("r2", 2, "../escape.md", _sha256(b"x"), []),
    ])

    code = recover.main(["--root", str(tmp_path), "--ledger", str(ledger)])

    assert code == 2
