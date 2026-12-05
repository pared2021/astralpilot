"""审计链锚点干净克隆可复现性预检的确定性测试与负对照。

三个必须固定的不变量：
1. REQUIRED_EVIDENCE_ROLES 与 scripts/handoff.py 保持一致，不得漂移；
2. 已跟踪路径永远有 HEAD 条目，tracked_absent_in_clone 恒为 0；
3. 源码树摘要算法与 scripts/handoff.py 的 source_tree_hash 一致。
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from scripts import audit_chain_anchor_reproducibility as chain

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="需要 git 才能测量检出字节")


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True)


def _init_repo(root: Path, autocrlf: str = "false") -> None:
    _git(root, "init", "-q")
    _git(root, "config", "--local", "core.autocrlf", autocrlf)
    _git(root, "config", "--local", "user.name", "chain-test")
    _git(root, "config", "--local", "user.email", "chain@example.invalid")
    _git(root, "config", "--local", "commit.gpgsign", "false")


def _commit(root: Path, message: str = "commit") -> None:
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)


def _write(root: Path, relative: str, data: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data, encoding="utf-8")


def _write_bytes(root: Path, relative: str, data: bytes) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _independent_source_tree_digest(root: Path) -> tuple[str, int]:
    """独立复刻 source_tree_hash，不调用被测实现。"""
    paths: list[Path] = []
    for directory in ("astralpilot", "mockgame", "scripts", "tests"):
        base = root / directory
        if base.is_dir():
            paths.extend(path for path in base.rglob("*.py") if "__pycache__" not in path.parts)
    for relative in ("pyproject.toml", "start_astralpilot.bat"):
        path = root / relative
        if path.is_file():
            paths.append(path)
    digest = hashlib.sha256()
    for path in sorted(paths, key=lambda item: item.resolve().relative_to(root.resolve()).as_posix()):
        digest.update(path.resolve().relative_to(root.resolve()).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest(), len(paths)


def _materialize_chain(root: Path) -> None:
    for relative in chain.REQUIRED_EVIDENCE_ROLES.values():
        _write(root, relative, "role\n")
    for relative in chain.CHAIN_STATE_FILES:
        if relative != "handoff.json":
            _write(root, relative, "state\n")
    _write(root, "astralpilot/pkg.py", "pkg = 1\n")
    _write(root, "mockgame/game.py", "game = 1\n")
    _write(root, "pyproject.toml", "[project]\n")
    _write(root, "start_astralpilot.bat", "@echo off\n")


def _write_handoff(root: Path, code_version: dict[str, Any], evidence_files: list[dict[str, Any]]) -> None:
    _write(
        root,
        "handoff.json",
        json.dumps({"code_version": code_version, "evidence_files": evidence_files}, ensure_ascii=False),
    )


def _audit(root: Path, **kwargs: Any) -> dict[str, Any]:
    return chain.audit(root, root / "handoff.json", **kwargs)


def _finding(report: dict[str, Any], path: str) -> dict[str, Any]:
    matches = [item for item in report["findings"] if item["path"] == path]
    assert matches, f"findings 中缺少 {path}"
    return matches[0]


def test_required_roles_match_handoff_module() -> None:
    from scripts import handoff

    assert chain.REQUIRED_EVIDENCE_ROLES == handoff.REQUIRED_EVIDENCE_ROLES
    assert chain.SOURCE_TREE_DIRS == ("astralpilot", "mockgame", "scripts", "tests")


def test_source_tree_selection_matches_handoff_module(tmp_path: Path) -> None:
    from scripts import handoff

    _init_repo(tmp_path)
    _materialize_chain(tmp_path)
    _write(tmp_path, "scripts/extra.py", "extra = 1\n")
    _write(tmp_path, "scripts/__pycache__/skip.py", "skip = 1\n")
    _write(tmp_path, "docs/not_source.py", "docs = 1\n")

    mine = chain._source_tree_paths(tmp_path)
    theirs = handoff.source_tree_hash(tmp_path)

    assert len(mine) == theirs["files"]
    assert "scripts/__pycache__/skip.py" not in mine
    assert "docs/not_source.py" not in mine
    assert chain._source_tree_digest(
        tmp_path, mine, {relative: (tmp_path / relative).read_bytes() for relative in mine}
    ) == theirs["sha256"]


def test_tracked_paths_never_absent_in_clone(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _write(tmp_path, "a b.txt", "spaced\n")
    _write(tmp_path, "nested/deep/c.txt", "deep\n")
    _write(tmp_path, "handoff.json", json.dumps({"code_version": {}, "evidence_files": []}))
    _commit(tmp_path)

    report = _audit(tmp_path, all_findings=True)

    assert report["tracked_absent_in_clone"] == 0
    assert _finding(report, "a b.txt")["in_head"] is True
    assert _finding(report, "nested/deep/c.txt")["classification"] == "reproducible"


def test_clean_tracked_file_is_reproducible(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _write(tmp_path, "note.md", "clean\n")
    _write(tmp_path, "handoff.json", json.dumps({"code_version": {}, "evidence_files": []}))
    _commit(tmp_path)

    report = _audit(tmp_path, all_findings=True)

    assert _finding(report, "note.md")["classification"] == "reproducible"
    assert report["classification_counts"]["reproducible"] >= 1


def test_dirty_tracked_file_is_uncommitted_change(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _write(tmp_path, "note.md", "clean\n")
    _write(tmp_path, "handoff.json", json.dumps({"code_version": {}, "evidence_files": []}))
    _commit(tmp_path)
    _write(tmp_path, "note.md", "edited\n")

    report = _audit(tmp_path)

    entry = _finding(report, "note.md")
    assert entry["classification"] == "uncommitted_change"
    assert entry["dirty"] is True


def test_lf_worktree_file_is_eol_drift_under_autocrlf(tmp_path: Path) -> None:
    _init_repo(tmp_path, autocrlf="true")
    _write_bytes(tmp_path, "note.md", b"clean\n")
    _write(tmp_path, "handoff.json", json.dumps({"code_version": {}, "evidence_files": []}))
    _commit(tmp_path)

    report = _audit(tmp_path)

    assert _finding(report, "note.md")["classification"] == "eol_drift"
    assert _finding(report, "note.md")["dirty"] is False


def test_mixed_eol_file_is_content_drift(tmp_path: Path) -> None:
    _init_repo(tmp_path, autocrlf="true")
    _write_bytes(tmp_path, "mixed.txt", b"a\r\nb\nc\r\n")
    _write(tmp_path, "handoff.json", json.dumps({"code_version": {}, "evidence_files": []}))
    _commit(tmp_path)

    report = _audit(tmp_path)

    entry = _finding(report, "mixed.txt")
    assert entry["classification"] == "content_drift"
    assert entry["dirty"] is False


def test_ignored_path_is_absent_in_clone(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _write(tmp_path, ".gitignore", "secret/\n")
    _write(tmp_path, "secret/token.json", "{}\n")
    _write_handoff(tmp_path, {}, [{"path": "secret/token.json", "sha256": "0" * 64, "role": "test"}])
    _commit(tmp_path)

    report = _audit(tmp_path)

    entry = _finding(report, "secret/token.json")
    assert entry["classification"] == "ignored_absent_in_clone"
    assert entry["in_head"] is False
    assert "secret/token.json" in report["handoff_evidence"]["absent_in_clone_paths"]


def test_untracked_path_is_absent_in_clone(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _write(tmp_path, "kept.txt", "kept\n")
    _write_handoff(tmp_path, {}, [{"path": "loose.txt", "sha256": "0" * 64, "role": "test"}])
    _commit(tmp_path)
    _write(tmp_path, "loose.txt", "loose\n")

    report = _audit(tmp_path)

    entry = _finding(report, "loose.txt")
    assert entry["classification"] == "untracked_absent_in_clone"
    assert entry["tracked"] is False


def test_missing_worktree_file_is_reported(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _write(tmp_path, "gone.txt", "gone\n")
    _write(tmp_path, "handoff.json", json.dumps({"code_version": {}, "evidence_files": []}))
    _commit(tmp_path)
    (tmp_path / "gone.txt").unlink()

    report = _audit(tmp_path)

    entry = _finding(report, "gone.txt")
    assert entry["classification"] == "missing_in_worktree"
    assert entry["in_head"] is True


def test_chain_is_reproducible_when_every_anchor_is_committed(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _materialize_chain(tmp_path)
    _commit(tmp_path, "materialize chain")
    digest, files = _independent_source_tree_digest(tmp_path)
    evidence = [
        {
            "path": relative,
            "sha256": hashlib.sha256((tmp_path / relative).read_bytes()).hexdigest(),
            "role": "test",
        }
        for relative in sorted(chain.REQUIRED_EVIDENCE_ROLES.values())
    ]
    _write_handoff(tmp_path, {"sha256": digest, "files": files}, evidence)
    _commit(tmp_path, "add handoff")

    report = _audit(tmp_path)

    assert report["tracked_absent_in_clone"] == 0
    assert report["source_tree"]["reproducible"] is True
    assert report["source_tree"]["worktree_matches_recorded"] is True
    assert report["source_tree"]["absent_in_head_members"] == []
    assert report["source_tree"]["clean_clone_sha256"] == digest
    assert report["required_roles_reproducible"] == report["required_roles_total"]
    assert report["blockers"] == []
    assert report["chain_reproducible_on_clean_clone"] is True


def test_ignored_required_role_becomes_a_blocker(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _materialize_chain(tmp_path)
    role_path = chain.REQUIRED_EVIDENCE_ROLES["objective_round_audit"]
    _write(tmp_path, ".gitignore", f"{role_path}\n")
    _commit(tmp_path, "materialize chain")
    digest, files = _independent_source_tree_digest(tmp_path)
    _write_handoff(tmp_path, {"sha256": digest, "files": files}, [])
    _commit(tmp_path, "add handoff")

    report = _audit(tmp_path)

    assert report["chain_reproducible_on_clean_clone"] is False
    blocker_paths = {item["path"] for item in report["blockers"]}
    assert role_path in blocker_paths
    role_entry = [item for item in report["required_evidence_roles"] if item["role"] == "objective_round_audit"][0]
    assert role_entry["classification"] == "ignored_absent_in_clone"


def test_handoff_evidence_mismatch_is_reported(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _write(tmp_path, "evidence.md", "real\n")
    _write(tmp_path, "handoff.json", json.dumps({"code_version": {}, "evidence_files": []}))
    _commit(tmp_path)
    _write_handoff(
        tmp_path,
        {},
        [{"path": "evidence.md", "sha256": "0" * 64, "role": "test"}],
    )

    report = _audit(tmp_path)

    assert "evidence.md" in report["handoff_evidence"]["mismatched_paths"]
    assert _finding(report, "evidence.md")["recorded_matches_checkout"] is False


def test_source_tree_is_not_reproducible_when_member_absent_in_head(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _write(tmp_path, "scripts/only.py", "only = 1\n")
    _write(tmp_path, "handoff.json", json.dumps({"code_version": {}, "evidence_files": []}))
    _commit(tmp_path)
    _write(tmp_path, "scripts/late.py", "late = 1\n")
    digest, files = _independent_source_tree_digest(tmp_path)
    _write_handoff(tmp_path, {"sha256": digest, "files": files}, [])

    report = _audit(tmp_path)

    assert report["source_tree"]["reproducible"] is False
    assert "scripts/late.py" in report["source_tree"]["absent_in_head_members"]
    assert report["source_tree"]["files_in_head"] == 1
    assert report["source_tree"]["files_worktree"] == 2
    assert report["source_tree"]["worktree_matches_recorded"] is False
    assert report["chain_reproducible_on_clean_clone"] is False


def test_all_findings_flag_includes_reproducible_files(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _write(tmp_path, "plain.txt", "plain\n")
    _write(tmp_path, "handoff.json", json.dumps({"code_version": {}, "evidence_files": []}))
    _commit(tmp_path)

    default = _audit(tmp_path)
    full = _audit(tmp_path, all_findings=True)

    assert len(full["findings"]) >= len(default["findings"])
    assert any(item["path"] == "plain.txt" for item in full["findings"])


def test_exit_code_is_one_when_blockers_exist(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _init_repo(tmp_path)
    _write(tmp_path, "note.md", "clean\n")
    _write(tmp_path, "handoff.json", json.dumps({"code_version": {}, "evidence_files": []}))
    _commit(tmp_path)

    code = chain.main(["--root", str(tmp_path), "--handoff", str(tmp_path / "handoff.json")])

    assert code == 1
    assert "chain_reproducible_on_clean_clone=False" in capsys.readouterr().out


def test_exit_code_is_zero_when_chain_reproducible(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _init_repo(tmp_path)
    _materialize_chain(tmp_path)
    _commit(tmp_path, "materialize chain")
    digest, files = _independent_source_tree_digest(tmp_path)
    evidence = [
        {
            "path": relative,
            "sha256": hashlib.sha256((tmp_path / relative).read_bytes()).hexdigest(),
            "role": "test",
        }
        for relative in sorted(chain.REQUIRED_EVIDENCE_ROLES.values())
    ]
    _write_handoff(tmp_path, {"sha256": digest, "files": files}, evidence)
    _commit(tmp_path, "add handoff")

    code = chain.main(["--root", str(tmp_path), "--handoff", str(tmp_path / "handoff.json")])

    assert code == 0
    assert "chain_reproducible_on_clean_clone=True" in capsys.readouterr().out


def test_missing_handoff_returns_exit_two(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = chain.main(["--root", str(tmp_path), "--handoff", str(tmp_path / "absent.json")])

    assert code == 2
    assert "blocked:" in capsys.readouterr().out


def test_handoff_dependency_is_recorded(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _write(tmp_path, "note.md", "clean\n")
    _write(tmp_path, "handoff.json", json.dumps({"code_version": {}, "evidence_files": []}))
    _commit(tmp_path)

    report = _audit(tmp_path)

    assert report["handoff_sha256"] == hashlib.sha256((tmp_path / "handoff.json").read_bytes()).hexdigest()
    assert report["handoff_is_dirty"] is False


def _redaction_fixture(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _write(tmp_path, ".gitignore", "secret/\n")
    _write(tmp_path, "secret/token.json", "{}\n")
    _write(tmp_path, "kept.txt", "kept\n")
    _write_handoff(
        tmp_path,
        {},
        [
            {"path": "secret/token.json", "sha256": "0" * 64, "role": "test"},
            {"path": "kept.txt", "sha256": "0" * 64, "role": "test"},
            {"path": "loose.txt", "sha256": "0" * 64, "role": "test"},
        ],
    )
    _commit(tmp_path)
    _write(tmp_path, "loose.txt", "loose\n")


def test_redact_drops_ignored_and_untracked_paths(tmp_path: Path) -> None:
    _redaction_fixture(tmp_path)

    full = _audit(tmp_path, all_findings=True)
    redacted = _audit(tmp_path, all_findings=True, redact=True)

    full_paths = [item["path"] for item in full["findings"]]
    redacted_paths = [item["path"] for item in redacted["findings"]]
    assert "secret/token.json" in full_paths
    assert "loose.txt" in full_paths
    assert "secret/token.json" not in redacted_paths
    assert "loose.txt" not in redacted_paths
    assert "kept.txt" in redacted_paths
    assert redacted["redaction"]["redacted"] is True


def test_redact_keeps_required_role_paths(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _write(tmp_path, "note.md", "clean\n")
    _write_handoff(tmp_path, {}, [])
    _commit(tmp_path)

    redacted = _audit(tmp_path, redact=True)

    role_paths = [item["path"] for item in redacted["required_evidence_roles"]]
    assert set(role_paths) == set(chain.REQUIRED_EVIDENCE_ROLES.values())
    assert [item["path"] for item in redacted["chain_state_files"]] == list(chain.CHAIN_STATE_FILES)


def test_redact_preserves_aggregates(tmp_path: Path) -> None:
    _redaction_fixture(tmp_path)

    full = _audit(tmp_path, all_findings=True)
    redacted = _audit(tmp_path, all_findings=True, redact=True)

    assert redacted["redaction"]["findings_before"] == len(full["findings"])
    assert redacted["redaction"]["findings_after"] == len(redacted["findings"])
    assert redacted["redaction"]["blockers_before"] == len(full["blockers"])
    assert redacted["classification_counts"] == full["classification_counts"]
    assert redacted["required_roles_total"] == full["required_roles_total"]
    assert redacted["tracked_absent_in_clone"] == full["tracked_absent_in_clone"]


def test_main_redact_writes_redacted_output(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _init_repo(tmp_path)
    _write(tmp_path, "note.md", "clean\n")
    _write_handoff(tmp_path, {}, [])
    _commit(tmp_path)
    out_path = tmp_path / "out" / "chain.json"

    code = chain.main(
        [
            "--root",
            str(tmp_path),
            "--handoff",
            str(tmp_path / "handoff.json"),
            "--redact",
            "--out",
            str(out_path),
        ]
    )

    assert code == 1
    written = json.loads(out_path.read_text(encoding="utf-8"))
    assert written["redaction"]["redacted"] is True
    assert "redacted=True" in capsys.readouterr().out


def test_summary_only_suppresses_blocker_lines(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _init_repo(tmp_path)
    _write(tmp_path, "note.md", "clean\n")
    _write_handoff(tmp_path, {}, [])
    _commit(tmp_path)
    base = ["--root", str(tmp_path), "--handoff", str(tmp_path / "handoff.json")]

    chain.main(base)
    verbose = capsys.readouterr().out
    chain.main(base + ["--summary-only"])
    quiet = capsys.readouterr().out

    assert "  blocker " in verbose
    assert "  blocker " not in quiet
    assert "blockers=" in quiet
