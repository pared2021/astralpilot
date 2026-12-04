"""证据入库范围与隐私预检的确定性测试与负对照。

关键安全约束：输出中绝不能出现匹配到的敏感值，只允许出现模式名称与次数。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from scripts import audit_evidence_intake_readiness as intake

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="需要 git 才能区分已跟踪与被忽略文件")


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True)


def _init_repo(root: Path) -> None:
    _git(root, "init", "-q")
    _git(root, "config", "--local", "core.autocrlf", "false")
    _git(root, "config", "--local", "user.name", "intake-test")
    _git(root, "config", "--local", "user.email", "intake@example.invalid")
    _git(root, "config", "--local", "commit.gpgsign", "false")


def _commit(root: Path, paths: list[str], message: str) -> None:
    _git(root, "add", "--", *paths)
    _git(root, "commit", "-q", "-m", message)


def _audit(root: Path, **kwargs: Any) -> dict[str, Any]:
    return intake.audit(root, **kwargs)


def test_clean_text_file_has_no_hits(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "note.md").write_text("本轮只做只读观察。\n", encoding="utf-8")
    _commit(tmp_path, ["note.md"], "add note")

    result = _audit(tmp_path, scope="")

    assert result["summary"]["tracked"]["text_files_with_pattern_hits"] == 0
    assert result["needs_review_total"] == 0


def test_credential_keyword_is_counted_without_leaking_value(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    secret = "hunter2-should-never-appear"
    (tmp_path / "conf.txt").write_text(f"password={secret}\n", encoding="utf-8")
    _commit(tmp_path, ["conf.txt"], "add conf")

    result = _audit(tmp_path, scope="")
    payload = json.dumps(result, ensure_ascii=False)

    entry = [item for item in result["findings"] if item["path"] == "conf.txt"][0]
    assert entry["pattern_counts"]["credential_keyword"] >= 1
    assert secret not in payload
    assert result["needs_review_total"] >= 1


def test_email_is_counted_without_leaking_value(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    address = "player-uid-12345@example.com"
    (tmp_path / "log.txt").write_text(f"contact {address}\n", encoding="utf-8")
    _commit(tmp_path, ["log.txt"], "add log")

    result = _audit(tmp_path, scope="")
    payload = json.dumps(result, ensure_ascii=False)

    entry = [item for item in result["findings"] if item["path"] == "log.txt"][0]
    assert entry["pattern_counts"]["email"] == 1
    assert address not in payload


def test_identity_keyword_is_counted(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "note.txt").write_text("本局 UID 与区服信息见截图。\n", encoding="utf-8")
    _commit(tmp_path, ["note.txt"], "add note")

    result = _audit(tmp_path, scope="")

    entry = [item for item in result["findings"] if item["path"] == "note.txt"][0]
    assert entry["pattern_counts"]["identity_keyword"] >= 1


def test_long_digit_run_is_counted(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "note.txt").write_text("value 123456789012345 end\n", encoding="utf-8")
    _commit(tmp_path, ["note.txt"], "add note")

    result = _audit(tmp_path, scope="")

    entry = [item for item in result["findings"] if item["path"] == "note.txt"][0]
    assert entry["pattern_counts"]["long_digit_run"] >= 1


def test_image_is_classified_by_magic_bytes(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "shot.bin").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
    _commit(tmp_path, ["shot.bin"], "add shot")

    result = _audit(tmp_path, scope="")

    entry = [item for item in result["findings"] if item["path"] == "shot.bin"][0]
    assert entry["kind"] == "image"
    assert result["summary"]["tracked"]["kind_counts"]["image"] == 1
    assert result["needs_review_total"] >= 1


def test_binary_file_is_classified_binary(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "store.db").write_bytes(b"SQLite format 3\x00\x01\x02")
    _commit(tmp_path, ["store.db"], "add db")

    result = _audit(tmp_path, scope="")

    entry = [item for item in result["findings"] if item["path"] == "store.db"][0]
    assert entry["kind"] == "binary"
    assert entry.get("pattern_counts") is None


def test_large_file_is_flagged(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "big.bin").write_bytes(b"\x00" * 128)
    _commit(tmp_path, ["big.bin"], "add big")

    result = _audit(tmp_path, scope="", large_file_bytes=10)

    entry = [item for item in result["findings"] if item["path"] == "big.bin"][0]
    assert entry["exceeds_large_file_threshold"] is True
    assert result["summary"]["tracked"]["large_files"]


def test_read_budget_exhaustion_is_reported(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "a.txt").write_text("a" * 50, encoding="utf-8")
    (tmp_path / "b.txt").write_text("b" * 50, encoding="utf-8")
    _commit(tmp_path, ["a.txt", "b.txt"], "add texts")

    result = _audit(tmp_path, scope="", read_budget_bytes=60)

    assert result["read_budget_exhausted"] is True
    assert any(item.get("text_scanned") is False for item in result["findings"])


def test_truncated_read_is_marked(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "a.txt").write_text("a" * 100, encoding="utf-8")
    _commit(tmp_path, ["a.txt"], "add text")

    result = _audit(tmp_path, scope="", max_read_bytes=10)

    entry = [item for item in result["findings"] if item["path"] == "a.txt"][0]
    assert entry["truncated"] is True


def test_ignored_files_are_grouped_and_scoped(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / ".gitignore").write_text("evidence/\n", encoding="utf-8")
    _commit(tmp_path, [".gitignore"], "ignore evidence")
    evidence = tmp_path / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "gate.md").write_text("gate\n", encoding="utf-8")
    other = tmp_path / "elsewhere"
    other.mkdir(parents=True, exist_ok=True)
    (other / "x.md").write_text("x\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("evidence/\nelsewhere/\n", encoding="utf-8")
    _commit(tmp_path, [".gitignore"], "ignore both")

    result = _audit(tmp_path, scope="evidence")

    assert result["summary"]["ignored_in_scope"]["files"] == 1
    assert result["ignored_files_outside_scope"] == 1


def test_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _init_repo(tmp_path)
    (tmp_path / "note.md").write_text("clean\n", encoding="utf-8")
    _commit(tmp_path, ["note.md"], "add note")
    out_path = tmp_path / "out" / "intake.json"

    clean_code = intake.main(["--root", str(tmp_path), "--scope", "", "--out", str(out_path)])
    assert clean_code == 0
    assert out_path.is_file()

    (tmp_path / "shot.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
    _commit(tmp_path, ["shot.png"], "add shot")
    flagged_code = intake.main(["--root", str(tmp_path), "--scope", ""])
    assert flagged_code == 1
    assert "needs_review_total" in capsys.readouterr().out


def test_pattern_names_are_stable() -> None:
    assert intake.PATTERN_NAMES == (
        "credential_keyword",
        "identity_keyword",
        "email",
        "email_non_reserved",
        "long_digit_run",
    )


def test_reserved_domain_email_is_not_counted_as_non_reserved(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "fixture.txt").write_text("contact fixture@example.invalid\n", encoding="utf-8")
    _commit(tmp_path, ["fixture.txt"], "add fixture")

    result = _audit(tmp_path, scope="")

    entry = [item for item in result["findings"] if item["path"] == "fixture.txt"][0]
    assert entry["pattern_counts"]["email"] == 1
    assert entry["pattern_counts"]["email_non_reserved"] == 0
    assert result["summary"]["tracked"]["files_with_non_reserved_email"] == 0


def test_non_reserved_domain_email_is_counted(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "real.txt").write_text("contact someone@corp-domain.example\n", encoding="utf-8")
    _commit(tmp_path, ["real.txt"], "add real")

    result = _audit(tmp_path, scope="")

    entry = [item for item in result["findings"] if item["path"] == "real.txt"][0]
    assert entry["pattern_counts"]["email_non_reserved"] == 1
    assert result["summary"]["tracked"]["files_with_non_reserved_email"] == 1


def test_top_level_bytes_are_reported(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "a.md").write_text("a\n", encoding="utf-8")
    _commit(tmp_path, ["a.md"], "add a")

    result = _audit(tmp_path, scope="")

    assert result["summary"]["tracked"]["top_level_bytes"]
    assert result["summary"]["tracked"]["top_level_bytes"][0]["bytes"] > 0


def test_guide_path_is_a_known_identity_false_positive() -> None:
    paths = ["scripts/audit_guide_page_frames.py", "tests/test_phone_menu_guide.py"]

    assert intake._scan_paths(paths)["identity_keyword"] == 2
    assert intake._identity_hits_excluding_guide(paths) == 0


def test_redact_removes_findings_and_sample_paths(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "shot.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
    (tmp_path / "note.txt").write_text("password=abc\n", encoding="utf-8")
    _commit(tmp_path, ["shot.png", "note.txt"], "add files")

    full = _audit(tmp_path, scope="")
    redacted = intake.redact(full)

    assert "findings" not in redacted
    payload = json.dumps(redacted, ensure_ascii=False)
    assert "shot.png" not in payload
    assert "note.txt" not in payload
    assert redacted["summary"]["tracked"]["image_samples_count"] == 1
    assert redacted["summary"]["tracked"]["hit_samples_count"] == 1
    assert "image_samples" not in redacted["summary"]["tracked"]
    assert "hit_samples" not in redacted["summary"]["tracked"]


def test_redact_keeps_aggregates_and_pattern_totals(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "note.txt").write_text("password=abc\nuid 123456789012345\n", encoding="utf-8")
    _commit(tmp_path, ["note.txt"], "add note")

    full = _audit(tmp_path, scope="")
    redacted = intake.redact(full)

    assert redacted["summary"] == intake.redact(full)["summary"]
    assert redacted["needs_review_total"] == full["needs_review_total"]
    assert redacted["pattern_totals"]["tracked"]["credential_keyword"] >= 1
    assert redacted["pattern_totals"]["tracked"]["long_digit_run"] >= 1
    assert redacted["coverage"]["tracked"]["text_files_truncated"] == 0
    assert redacted["coverage"]["tracked"]["text_files_not_scanned"] == 0


def test_redact_reports_output_path_scan_counts_only(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "big.bin").write_bytes(b"\x00" * 128)
    _commit(tmp_path, ["big.bin"], "add big")

    redacted = intake.redact(_audit(tmp_path, scope="", large_file_bytes=10))
    redaction = redacted["redaction"]

    assert redaction["redacted"] is True
    assert redaction["output_path_count"] >= 1
    assert set(redaction["output_path_scan"]) == {
        "email",
        "long_digit_run",
        "identity_keyword",
        "credential_keyword",
    }
    assert all(isinstance(value, int) for value in redaction["output_path_scan"].values())
    assert isinstance(redaction["identity_hits_excluding_guide"], int)


def test_redact_never_contains_matched_value(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    secret = "hunter2-should-never-appear"
    address = "player-uid-12345@corp-domain.example"
    (tmp_path / "conf.txt").write_text(f"password={secret}\ncontact {address}\n", encoding="utf-8")
    _commit(tmp_path, ["conf.txt"], "add conf")

    redacted = intake.redact(_audit(tmp_path, scope=""))
    payload = json.dumps(redacted, ensure_ascii=False)

    assert secret not in payload
    assert address not in payload
    assert redacted["pattern_totals"]["tracked"]["email_non_reserved"] == 1


def test_redact_coverage_reports_truncated_files(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "a.txt").write_text("a" * 100, encoding="utf-8")
    _commit(tmp_path, ["a.txt"], "add text")

    redacted = intake.redact(_audit(tmp_path, scope="", max_read_bytes=10))

    assert redacted["coverage"]["tracked"]["text_files_truncated"] == 1


def test_main_redact_writes_redacted_output(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _init_repo(tmp_path)
    (tmp_path / "shot.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
    _commit(tmp_path, ["shot.png"], "add shot")
    out_path = tmp_path / "out" / "intake_redacted.json"

    code = intake.main(
        ["--root", str(tmp_path), "--scope", "", "--redact", "--out", str(out_path)]
    )

    assert code == 1
    written = json.loads(out_path.read_text(encoding="utf-8"))
    assert "findings" not in written
    assert written["redaction"]["redacted"] is True
    assert "redacted=True" in capsys.readouterr().out


def test_redact_drops_top_level_entries_that_are_file_names(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "note.txt").write_text("clean\n", encoding="utf-8")
    (tmp_path / "deep").mkdir(parents=True, exist_ok=True)
    (tmp_path / "deep" / "inner.txt").write_text("clean\n", encoding="utf-8")
    _commit(tmp_path, ["note.txt", "deep/inner.txt"], "add files")

    redacted = intake.redact(_audit(tmp_path, scope=""))
    prefixes = [item["prefix"] for item in redacted["summary"]["tracked"]["top_level_bytes"]]

    assert "note.txt" not in prefixes
    assert redacted["redaction"]["dropped_top_level_entries"] >= 1
    assert all("/" in prefix or prefix in {"deep"} for prefix in prefixes)


def test_exclude_removes_paths_from_both_groups(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "keep.txt").write_text("clean\n", encoding="utf-8")
    (tmp_path / "drop.txt").write_text("clean\n", encoding="utf-8")
    _commit(tmp_path, ["keep.txt", "drop.txt"], "add files")

    result = _audit(tmp_path, scope="", exclude=("drop.txt",))

    paths = [item["path"] for item in result["findings"]]
    assert "keep.txt" in paths
    assert "drop.txt" not in paths
    assert result["excluded_paths"] == ["drop.txt"]
    assert result["summary"]["tracked"]["files"] == 1


def test_main_auto_excludes_its_own_out_path(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "note.md").write_text("clean\n", encoding="utf-8")
    _commit(tmp_path, ["note.md"], "add note")
    out_path = tmp_path / "data" / "reports" / "intake.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("{}", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("data/\n", encoding="utf-8")
    _commit(tmp_path, [".gitignore"], "ignore data")

    code = intake.main(["--root", str(tmp_path), "--scope", "data", "--out", str(out_path)])

    assert code == 0
    written = json.loads(out_path.read_text(encoding="utf-8"))
    assert written["excluded_paths"] == ["data/reports/intake.json"]
    assert written["summary"]["ignored_in_scope"]["files"] == 0
