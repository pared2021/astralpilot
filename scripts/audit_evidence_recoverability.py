"""证据漂移可恢复性判定器（只读）。

为什么需要它：轮次账本把每轮报告与证据文件的 SHA-256 钉死。当某个登记哈希与
当前文件不一致时，真正决定"能不能修复"的只有一个问题：账本登记的那份字节是否
还存在于工作区、git 历史，或某种确定性编码归一化之中。本脚本只回答这一个问题，
不修改任何文件，不重写任何历史，不生成替代证据。

分类含义：
- intact：当前文件与登记哈希一致，无需调查。
- recoverable_from_git：git 历史中存在某个 blob 的 SHA-256 等于登记哈希。
- recoverable_by_normalization：当前字节经确定性归一化后等于登记哈希。
- unrecoverable：以上都不成立，登记字节已不可获得。
- missing_file：登记路径当前不存在。

退出码：0 未发现漂移；1 发现漂移（分类见报告）；2 关键材料不可读（blocked）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LEDGER = ROOT / "data/reports/objective_rounds.jsonl"

CLASSIFICATIONS = (
    "intact",
    "recoverable_from_git",
    "recoverable_by_normalization",
    "unrecoverable",
    "missing_file",
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _normalization_variants(data: bytes) -> dict[str, bytes]:
    """与人工复核完全一致的六种确定性字节变体。"""
    lf = data.replace(b"\r\n", b"\n")
    return {
        "raw": data,
        "lf": lf,
        "crlf": lf.replace(b"\n", b"\r\n"),
        "strip_trailing_whitespace": data.rstrip(),
        "strip_trailing_whitespace_newline": data.rstrip() + b"\n",
        "utf8_bom": b"\xef\xbb\xbf" + data,
    }


def _safe_path(root: Path, value: str) -> Path:
    relative = Path(value)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"证据路径必须是根目录内相对路径：{value}")
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"证据路径越界：{value}")
    return path


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        check=False,
    )


def _git_available(root: Path) -> bool:
    result = _git(root, "rev-parse", "--is-inside-work-tree")
    return result.returncode == 0 and result.stdout.strip() == b"true"


def _git_tracked(root: Path, relative: str) -> bool:
    result = _git(root, "ls-files", "--", relative)
    return result.returncode == 0 and bool(result.stdout.strip())


def _git_ignored(root: Path, relative: str) -> bool:
    result = _git(root, "check-ignore", "-q", "--", relative)
    return result.returncode == 0


def _git_history_hashes(root: Path, relative: str) -> list[tuple[str, str]]:
    log = _git(root, "log", "--format=%H", "--", relative)
    if log.returncode != 0:
        return []
    revisions = [line for line in log.stdout.decode("utf-8", "replace").split() if line]
    hashes: list[tuple[str, str]] = []
    for revision in revisions:
        show = _git(root, "show", f"{revision}:{relative}")
        if show.returncode == 0:
            hashes.append((revision, _sha256_bytes(show.stdout)))
    return hashes


def _classify(
    recorded: str,
    current: bytes | None,
    history: list[tuple[str, str]],
) -> tuple[str, str | None, str | None]:
    """返回 (分类, 命中的 git 修订, 命中的归一化名称)。"""
    if current is None:
        return "missing_file", None, None
    if _sha256_bytes(current) == recorded:
        return "intact", None, None
    for revision, digest in history:
        if digest == recorded:
            return "recoverable_from_git", revision, None
    for name, variant in _normalization_variants(current).items():
        if _sha256_bytes(variant) == recorded:
            return "recoverable_by_normalization", None, name
    return "unrecoverable", None, None


def _load_ledger(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        if isinstance(record, dict):
            records.append(record)
    return records


def _bindings(record: dict[str, Any]) -> list[tuple[str, str, str]]:
    bindings: list[tuple[str, str, str]] = []
    report_path = record.get("report_path")
    report_sha = record.get("report_sha256")
    if isinstance(report_path, str) and isinstance(report_sha, str) and report_sha:
        bindings.append(("report", report_path, report_sha))
    artifacts = record.get("artifacts")
    if isinstance(artifacts, list):
        for artifact in artifacts:
            if not isinstance(artifact, dict):
                continue
            path = artifact.get("path")
            digest = artifact.get("sha256")
            role = artifact.get("role")
            if isinstance(path, str) and isinstance(digest, str) and digest:
                bindings.append((str(role or "artifact"), path, digest))
    return bindings


def audit(
    root: Path,
    ledger_path: Path,
    round_ids: list[str] | None = None,
) -> dict[str, Any]:
    records = _load_ledger(ledger_path)
    git_available = _git_available(root)
    findings: list[dict[str, Any]] = []
    blocked: list[str] = []
    rounds_scanned = 0

    for record in records:
        if record.get("record_type") != "round":
            continue
        round_id = str(record.get("round_id") or "")
        if round_ids and round_id not in round_ids:
            continue
        rounds_scanned += 1
        for role, relative_value, recorded in _bindings(record):
            try:
                path = _safe_path(root, relative_value)
            except ValueError as exc:
                blocked.append(f"{round_id}: {exc}")
                continue
            relative = path.relative_to(root.resolve()).as_posix()
            current = path.read_bytes() if path.is_file() else None
            history: list[tuple[str, str]] = []
            tracked: bool | None = None
            ignored: bool | None = None
            if current is not None and _sha256_bytes(current) != recorded and git_available:
                history = _git_history_hashes(root, relative)
                tracked = _git_tracked(root, relative)
                ignored = _git_ignored(root, relative)
            classification, revision, normalization = _classify(recorded, current, history)
            findings.append({
                "round_id": round_id,
                "sequence": record.get("sequence"),
                "role": role,
                "path": relative,
                "recorded_sha256": recorded,
                "current_sha256": _sha256_bytes(current) if current is not None else None,
                "classification": classification,
                "matched_revision": revision,
                "matched_normalization": normalization,
                "tracked_in_git": tracked,
                "ignored_by_git": ignored,
                "revisions_checked": len(history),
            })

    counts = {name: 0 for name in CLASSIFICATIONS}
    for finding in findings:
        counts[finding["classification"]] += 1
    drift = [item for item in findings if item["classification"] != "intact"]
    return {
        "schema_version": 1,
        "mode": "objective_evidence_recoverability_audit",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "root": str(root),
        "ledger_path": str(ledger_path),
        "ledger_sha256": _sha256_bytes(ledger_path.read_bytes()),
        "git_available": git_available,
        "round_filter": round_ids or [],
        "rounds_scanned": rounds_scanned,
        "bindings_scanned": len(findings),
        "drift_total": len(drift),
        "classification_counts": counts,
        "unrecoverable_paths": [
            item["path"] for item in findings if item["classification"] == "unrecoverable"
        ],
        "missing_paths": [
            item["path"] for item in findings if item["classification"] == "missing_file"
        ],
        "findings": findings,
        "blocked_reasons": blocked,
        "note": "git 历史与归一化检查只对已漂移的绑定执行；intact 绑定不做 git 调用。",
    }


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(description="只读判定账本登记哈希是否仍可获得")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--ledger", default=str(DEFAULT_LEDGER))
    parser.add_argument("--out", default=None)
    parser.add_argument("--round-id", action="append", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    ledger_path = Path(args.ledger).resolve()
    if not ledger_path.is_file():
        print(f"blocked: ledger not found: {ledger_path}")
        return 2
    try:
        report = audit(root, ledger_path, args.round_id)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        print(f"blocked: {type(exc).__name__}: {exc}")
        return 2

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("mode=objective_evidence_recoverability_audit")
        print(f"git_available={report['git_available']}")
        print(f"rounds_scanned={report['rounds_scanned']}")
        print(f"bindings_scanned={report['bindings_scanned']}")
        print(f"drift_total={report['drift_total']}")
        for name in CLASSIFICATIONS:
            print(f"classification_{name}={report['classification_counts'][name]}")
        for item in report["findings"]:
            if item["classification"] == "intact":
                continue
            print(
                "finding "
                f"round={item['round_id']} role={item['role']} "
                f"classification={item['classification']} path={item['path']}"
            )
        for reason in report["blocked_reasons"]:
            print(f"blocked_reason={reason}")

    if report["blocked_reasons"]:
        return 2
    return 1 if report["drift_total"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
