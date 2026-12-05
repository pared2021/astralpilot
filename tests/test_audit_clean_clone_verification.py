"""干净克隆直接验证的确定性测试与负对照。

固定的不变量：
1. REQUIRED_EVIDENCE_ROLES 与 scripts/handoff.py 保持一致，不得漂移；
2. 两侧（clone / worktree）跑同一组检查，new_blocker_kinds 只保留克隆侧新出现的类别；
3. --redact 后的报告不含既未跟踪、也不属于必需角色的路径 token，只保留替换计数；
4. 脚本对被审计仓库只读：不向仓库内写任何文件。

第 21 条之后的集成测试使用临时 git 仓库与桩校验器，属于控制材料（fixture），
只用于验证比较与脱敏逻辑，不得计为真实能力证据。
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from scripts import audit_clean_clone_verification as module

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="需要 git 才能做真实克隆")

STUB_HANDOFF = r'''import hashlib
import json
import sys
from pathlib import Path


def source_tree_hash(root):
    root = Path(root)
    paths = [
        path
        for path in root.rglob("*.py")
        if "__pycache__" not in path.parts and ".git" not in path.parts
    ]
    paths.sort(key=lambda item: item.relative_to(root).as_posix())
    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.relative_to(root).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return {"files": len(paths), "sha256": digest.hexdigest()}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    root = Path(argv[argv.index("--root") + 1])
    out = Path(argv[argv.index("--out") + 1])
    state = json.loads((root / "stub_state.json").read_text(encoding="utf-8"))
    errors = list(state.get("handoff_errors", []))
    payload = {
        "status": "passed" if not errors else "failed",
        "errors": errors,
        "evidence_files_verified": state.get("evidence_files_verified", 0),
        "source_tree_recomputed": source_tree_hash(root),
    }
    out.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
'''

STUB_ROUNDS = '''import json
import sys
from pathlib import Path


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    root = Path(argv[argv.index("--root") + 1])
    out = Path(argv[argv.index("--out") + 1])
    state = json.loads((root / "stub_state.json").read_text(encoding="utf-8"))
    errors = list(state.get("round_errors", []))
    payload = {
        "status": "passed" if not errors else "failed",
        "errors": errors,
        "summary": {"rounds_total": state.get("rounds_total", 0)},
    }
    out.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
'''

UNTRACKED_SECRET_PATH = "data/real_frames/secret/manifest.json"


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True)


def _init_repo(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q")
    _git(root, "config", "--local", "core.autocrlf", "false")
    _git(root, "config", "--local", "user.name", "clone-test")
    _git(root, "config", "--local", "user.email", "clone@example.invalid")
    _git(root, "config", "--local", "commit.gpgsign", "false")


def _write(root: Path, relative: str, data: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data, encoding="utf-8")


def _commit(root: Path, exclude: tuple[str, ...] = ()) -> None:
    _git(root, "add", "-A")
    if exclude:
        _git(root, "reset", "-q", "--", *exclude)
    _git(root, "commit", "-q", "-m", "stub commit")


def _independent_source_tree_digest(root: Path) -> tuple[int, str]:
    """独立复刻桩仓库的 source_tree_hash，不调用被测实现。"""
    paths = [
        path
        for path in root.rglob("*.py")
        if "__pycache__" not in path.parts and ".git" not in path.parts
    ]
    digest = hashlib.sha256()
    for path in sorted(paths, key=lambda item: item.relative_to(root).as_posix()):
        digest.update(path.relative_to(root).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return len(paths), digest.hexdigest()


def _materialize(root: Path, state: dict[str, Any]) -> None:
    for relative in module.REQUIRED_EVIDENCE_ROLES.values():
        _write(root, relative, "role\n")
    _write(root, "scripts/__init__.py", "")
    _write(root, "scripts/handoff.py", STUB_HANDOFF)
    _write(root, "scripts/audit_objective_rounds.py", STUB_ROUNDS)
    _write(root, "stub_state.json", json.dumps(state, ensure_ascii=False))
    _write(root, ".gitattributes", "* -text\n")
    _write(root, ".gitignore", "__pycache__/\n")
    _write(root, "handoff.json", json.dumps({"code_version": {}, "evidence_files": []}))


def _record_source_tree(root: Path) -> None:
    files, digest = _independent_source_tree_digest(root)
    payload = json.loads((root / "handoff.json").read_text(encoding="utf-8"))
    payload["code_version"] = {"files": files, "sha256": digest}
    (root / "handoff.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _build_repo(root: Path, state: dict[str, Any], exclude: tuple[str, ...] = ()) -> Path:
    _init_repo(root)
    _materialize(root, state)
    _record_source_tree(root)
    _commit(root, exclude)
    return root


def _run_verify(root: Path, scratch: Path, redact: bool = False) -> dict[str, Any]:
    return module.verify(root, scratch, root / "handoff.json", redact=redact)


# ---------- 单元测试：常量与纯函数 ----------


def test_required_roles_match_handoff_module() -> None:
    from scripts import handoff

    assert module.REQUIRED_EVIDENCE_ROLES == handoff.REQUIRED_EVIDENCE_ROLES


def test_source_tree_probe_uses_handoff_source_tree_hash() -> None:
    assert "from scripts.handoff import source_tree_hash" in module.SOURCE_TREE_PROBE
    assert "sys.path.insert(0, str(Path.cwd()))" in module.SOURCE_TREE_PROBE


def test_script_does_not_import_worktree_auditor() -> None:
    source = Path(module.__file__).read_text(encoding="utf-8")
    assert "import audit_objective_rounds" not in source
    assert "from scripts import audit_objective_rounds" not in source


def test_summarize_counts_and_bounds_samples() -> None:
    errors = [f"evidence missing: data/reports/x{index}.json" for index in range(25)]
    summary = module._summarize(errors, module._handoff_error_category)
    assert summary["total"] == 25
    assert summary["categories"] == {"evidence_missing": 25}
    assert len(summary["samples"]["evidence_missing"]) == module.SAMPLE_LIMIT


def test_summarize_handles_empty_error_list() -> None:
    summary = module._summarize([], module._handoff_error_category)
    assert summary == {"total": 0, "categories": {}, "samples": {}}


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        ("evidence missing: data/reports/a.json", "evidence_missing"),
        ("evidence hash mismatch: data/reports/a.json", "evidence_hash_mismatch"),
        ("required evidence role missing: x", "required_role_missing"),
        ("something else entirely", "other"),
    ],
)
def test_handoff_error_category_mapping(error: str, expected: str) -> None:
    assert module._handoff_error_category(error) == expected


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        ("objective_001: artifact missing: data/a.log", "artifact_missing"),
        ("objective_001: artifact hash mismatch: data/a.log", "artifact_hash_mismatch"),
        ("objective_001: round report hash mismatch", "round_report_hash_mismatch"),
        ("objective hash mismatch", "objective_hash_mismatch"),
        ("historical manifest missing", "historical_manifest_missing"),
        ("unclassified problem", "other"),
    ],
)
def test_round_error_category_mapping(error: str, expected: str) -> None:
    assert module._round_error_category(error) == expected


def test_round_of_extracts_round_id() -> None:
    assert module._round_of("objective_034_independent_reverify: artifact missing: a") == (
        "objective_034_independent_reverify"
    )


def test_round_of_returns_none_for_global_error() -> None:
    assert module._round_of("historical manifest missing") is None


def test_redact_text_keeps_allowed_tokens() -> None:
    allowed = {"data/reports/objective_rounds.jsonl"}
    text, count = module._redact_text("evidence missing: data/reports/objective_rounds.jsonl", allowed)
    assert count == 0
    assert text == "evidence missing: data/reports/objective_rounds.jsonl"


def test_redact_text_redacts_untracked_tokens() -> None:
    text, count = module._redact_text(f"evidence missing: {UNTRACKED_SECRET_PATH}", set())
    assert count == 1
    assert UNTRACKED_SECRET_PATH not in text
    assert module.REDACTED in text


def test_redact_text_counts_multiple_replacements() -> None:
    text = f"a {UNTRACKED_SECRET_PATH} b data/other/thing.json c"
    redacted, count = module._redact_text(text, set())
    assert count == 2
    assert "data/other/thing.json" not in redacted


def test_redact_text_ignores_tokens_without_slash() -> None:
    text, count = module._redact_text("objective_034_independent_reverify failed", set())
    assert count == 0
    assert text == "objective_034_independent_reverify failed"


def test_redact_value_walks_nested_structures() -> None:
    stats = {"redacted_tokens": 0}
    payload = {"a": [f"x {UNTRACKED_SECRET_PATH}"], "b": {"c": 5, "d": None}}
    redacted = module._redact_value(payload, set(), stats)
    assert stats["redacted_tokens"] == 1
    assert redacted["b"] == {"c": 5, "d": None}
    assert UNTRACKED_SECRET_PATH not in json.dumps(redacted, ensure_ascii=False)


def test_parse_json_output_returns_none_for_empty_stdout() -> None:
    result = subprocess.CompletedProcess(args=[], returncode=0, stdout=b"   ", stderr=b"")
    assert module._parse_json_output(result) is None


def test_parse_json_output_returns_none_for_invalid_json() -> None:
    result = subprocess.CompletedProcess(args=[], returncode=0, stdout=b"not json", stderr=b"")
    assert module._parse_json_output(result) is None


def test_recorded_source_tree_handles_missing_file(tmp_path: Path) -> None:
    assert module._recorded_source_tree(tmp_path / "absent.json") == {"files": None, "sha256": None}


def test_recorded_source_tree_handles_malformed_payload(tmp_path: Path) -> None:
    path = tmp_path / "handoff.json"
    path.write_text('{"code_version": "not-an-object"}', encoding="utf-8")
    assert module._recorded_source_tree(path) == {"files": None, "sha256": None}


def test_tracked_paths_reads_git_ls_files(tmp_path: Path) -> None:
    root = _build_repo(tmp_path / "repo", {"handoff_errors": [], "round_errors": []})
    tracked = module._tracked_paths(root)
    assert "scripts/handoff.py" in tracked
    assert "handoff.json" in tracked


def test_role_presence_reports_missing_role(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir(parents=True)
    (root / "scripts").mkdir()
    (root / "scripts/audit_objective_rounds.py").write_text("x\n", encoding="utf-8")
    roles = {item["role"]: item["present"] for item in module._role_presence(root)}
    assert roles["objective_round_ledger_auditor"] is True
    assert roles["objective_round_ledger"] is False
    assert len(roles) == len(module.REQUIRED_EVIDENCE_ROLES)


def test_new_categories_only_reports_clone_side_categories() -> None:
    clone_block = {"errors": {"categories": {"evidence_missing": 3, "other": 1}}}
    worktree_block = {"errors": {"categories": {"other": 1}}}
    assert module._new_categories(clone_block, worktree_block) == ["evidence_missing"]


# ---------- 集成测试：真实 git clone + 桩校验器（控制材料） ----------


def test_verify_clean_when_both_sides_pass(tmp_path: Path) -> None:
    root = _build_repo(tmp_path / "repo", {"handoff_errors": [], "round_errors": []})
    report = _run_verify(root, tmp_path / "scratch")
    assert report["clone"]["exit_code"] == 0
    assert report["clean_clone_verified"] is True
    assert report["clone_introduced_new_blockers"] is False
    assert report["new_blocker_kinds"] == []
    assert report["clone_side"]["source_tree_matches_recorded"] is True
    assert report["worktree_side"]["source_tree_matches_recorded"] is True


def test_verify_reports_clone_only_missing_role(tmp_path: Path) -> None:
    root = _build_repo(
        tmp_path / "repo",
        {"handoff_errors": [], "round_errors": []},
        exclude=("data/reports/objective_round_audit.json",),
    )
    report = _run_verify(root, tmp_path / "scratch")
    assert report["clone_side"]["required_roles_missing"] == ["objective_round_audit"]
    assert report["worktree_side"]["required_roles_missing"] == []
    assert report["new_blocker_kinds"] == ["required_role_missing"]
    assert report["clone_introduced_new_blockers"] is True
    assert report["clean_clone_verified"] is False


def test_verify_reports_clone_only_source_tree_mismatch(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _init_repo(root)
    _materialize(root, {"handoff_errors": [], "round_errors": []})
    _write(root, "scripts/extra.py", "extra = 1\n")
    _record_source_tree(root)
    _commit(root, exclude=("scripts/extra.py",))

    report = _run_verify(root, tmp_path / "scratch")
    assert report["worktree_side"]["source_tree_matches_recorded"] is True
    assert report["clone_side"]["source_tree_matches_recorded"] is False
    assert report["new_blocker_kinds"] == ["source_tree_mismatch"]


def test_verify_reports_clone_only_error_categories(tmp_path: Path) -> None:
    root = _build_repo(
        tmp_path / "repo",
        {"handoff_errors": [f"evidence missing: {UNTRACKED_SECRET_PATH}"], "round_errors": []},
    )
    (root / "stub_state.json").write_text(
        json.dumps({"handoff_errors": [], "round_errors": []}), encoding="utf-8"
    )

    report = _run_verify(root, tmp_path / "scratch")
    assert report["clone_side"]["handoff_verify"]["status"] == "failed"
    assert report["worktree_side"]["handoff_verify"]["status"] == "passed"
    assert report["new_blocker_kinds"] == ["handoff_verify_failed"]
    assert report["new_error_categories"]["handoff_verify"] == ["evidence_missing"]
    assert report["new_error_categories"]["round_audit"] == []


def test_verify_redacts_untracked_paths_when_requested(tmp_path: Path) -> None:
    root = _build_repo(
        tmp_path / "repo",
        {"handoff_errors": [f"evidence missing: {UNTRACKED_SECRET_PATH}"], "round_errors": []},
    )
    report = _run_verify(root, tmp_path / "scratch", redact=True)
    serialized = json.dumps(report, ensure_ascii=False)
    assert UNTRACKED_SECRET_PATH not in serialized
    assert module.REDACTED in serialized
    assert report["redaction"]["redacted_tokens"] >= 1
    assert report["redaction"]["mode"] == "untracked-path"


def test_verify_keeps_untracked_paths_without_redact(tmp_path: Path) -> None:
    root = _build_repo(
        tmp_path / "repo",
        {"handoff_errors": [f"evidence missing: {UNTRACKED_SECRET_PATH}"], "round_errors": []},
    )
    report = _run_verify(root, tmp_path / "scratch", redact=False)
    serialized = json.dumps(report, ensure_ascii=False)
    assert UNTRACKED_SECRET_PATH in serialized
    assert "redaction" not in report


def test_verify_does_not_modify_audited_repo(tmp_path: Path) -> None:
    root = _build_repo(tmp_path / "repo", {"handoff_errors": [], "round_errors": []})
    before = _git(root, "status", "--porcelain").stdout
    _run_verify(root, tmp_path / "scratch")
    after = _git(root, "status", "--porcelain").stdout
    assert before == after


def test_verify_raises_when_clone_fails(tmp_path: Path) -> None:
    root = tmp_path / "not_a_repo"
    root.mkdir(parents=True)
    (root / "file.txt").write_text("x\n", encoding="utf-8")
    with pytest.raises(OSError):
        _run_verify(root, tmp_path / "scratch")


def test_main_returns_zero_when_clone_adds_no_new_blockers(tmp_path: Path) -> None:
    root = _build_repo(tmp_path / "repo", {"handoff_errors": [], "round_errors": []})
    out = tmp_path / "out.json"
    code = module.main(
        [
            "--root",
            str(root),
            "--handoff",
            str(root / "handoff.json"),
            "--scratch",
            str(tmp_path / "scratch"),
            "--out",
            str(out),
        ]
    )
    assert code == 0
    assert json.loads(out.read_text(encoding="utf-8"))["clone_introduced_new_blockers"] is False


def test_main_returns_one_when_clone_adds_new_blockers(tmp_path: Path) -> None:
    root = _build_repo(
        tmp_path / "repo",
        {"handoff_errors": [], "round_errors": []},
        exclude=("data/reports/objective_round_audit.json",),
    )
    code = module.main(
        [
            "--root",
            str(root),
            "--handoff",
            str(root / "handoff.json"),
            "--scratch",
            str(tmp_path / "scratch"),
        ]
    )
    assert code == 1


def test_main_returns_two_when_clone_fails(tmp_path: Path) -> None:
    root = tmp_path / "not_a_repo"
    root.mkdir(parents=True)
    (root / "file.txt").write_text("x\n", encoding="utf-8")
    code = module.main(
        [
            "--root",
            str(root),
            "--handoff",
            str(root / "handoff.json"),
            "--scratch",
            str(tmp_path / "scratch"),
        ]
    )
    assert code == 2
