"""干净克隆可复现性预检（只读）。

为什么需要它：轮次账本按"工作区字节"登记 SHA-256，而 git 检出时会按 core.autocrlf
等配置改写文本字节。同一 commit 在不同机器上检出的字节可能不同，于是一份登记哈希
在干净克隆上可能直接失配，而且失配原因不止一种。本脚本用 `git cat-file --filters`
实测"当前 git 配置下 HEAD 检出会写成什么字节"，再用 `-c core.autocrlf=false` 实测
LF 分支，并与登记哈希比对。

分类（按失配根因区分，直接决定 .gitattributes 能否修复）：
- reproducible：当前配置下的检出形式等于登记哈希。
- eol_drift：当前配置下失配，但强制 LF 的检出形式等于登记哈希；纯换行转换造成，
  仓库级 .gitattributes 可以修复。
- content_drift：两种检出形式都不等于登记哈希；HEAD 的内容本身就不是登记时的内容，
  换行策略无法修复。
- not_in_head：路径不在 HEAD 中，干净克隆根本不会产生该文件。

退出码：0 全部可复现；1 存在 eol_drift / content_drift / not_in_head；2 关键材料不可读。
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

CLASSIFICATIONS = ("reproducible", "eol_drift", "content_drift", "not_in_head")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_path(root: Path, value: str) -> Path:
    relative = Path(value)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"证据路径必须是根目录内相对路径：{value}")
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"证据路径越界：{value}")
    return path


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=False)


def _checkout_bytes(root: Path, relative: str, autocrlf: str | None) -> bytes | None:
    """返回 HEAD:<relative> 在指定 core.autocrlf 下检出时会写出的字节；不在 HEAD 中返回 None。"""
    prefix: tuple[str, ...] = ()
    if autocrlf is not None:
        prefix = ("-c", f"core.autocrlf={autocrlf}")
    result = _git(root, *prefix, "cat-file", "--filters", f"HEAD:{relative}")
    if result.returncode != 0:
        return None
    return result.stdout


def _load_ledger(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        if isinstance(record, dict):
            records.append(record)
    return records


def _bindings(records: list[dict[str, Any]], round_ids: list[str] | None) -> list[dict[str, Any]]:
    bindings: list[dict[str, Any]] = []
    for record in records:
        kind = record.get("record_type")
        if kind == "meta":
            path = record.get("objective_path")
            digest = record.get("objective_sha256")
            if isinstance(path, str) and isinstance(digest, str) and digest:
                bindings.append({
                    "round_ids": ["meta"],
                    "role": "objective",
                    "path": path,
                    "recorded_sha256": digest,
                })
            continue
        if kind != "round":
            continue
        round_id = str(record.get("round_id") or "")
        if round_ids and round_id not in round_ids:
            continue
        entries: list[tuple[str, Any, Any]] = [("report", record.get("report_path"), record.get("report_sha256"))]
        artifacts = record.get("artifacts")
        if isinstance(artifacts, list):
            for artifact in artifacts:
                if isinstance(artifact, dict):
                    entries.append((str(artifact.get("role") or "artifact"), artifact.get("path"), artifact.get("sha256")))
        for role, path, digest in entries:
            if isinstance(path, str) and isinstance(digest, str) and digest:
                bindings.append({
                    "round_ids": [round_id],
                    "role": role,
                    "path": path,
                    "recorded_sha256": digest,
                })
    return bindings


def audit(root: Path, ledger_path: Path, round_ids: list[str] | None = None) -> dict[str, Any]:
    records = _load_ledger(ledger_path)
    raw_bindings = _bindings(records, round_ids)

    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    order: list[tuple[str, str]] = []
    for binding in raw_bindings:
        key = (binding["path"], binding["recorded_sha256"])
        if key not in grouped:
            grouped[key] = {
                "round_ids": list(binding["round_ids"]),
                "role": binding["role"],
                "path": binding["path"],
                "recorded_sha256": binding["recorded_sha256"],
            }
            order.append(key)
        else:
            for round_id in binding["round_ids"]:
                if round_id not in grouped[key]["round_ids"]:
                    grouped[key]["round_ids"].append(round_id)

    findings: list[dict[str, Any]] = []
    blocked: list[str] = []
    for key in order:
        entry = grouped[key]
        try:
            path = _safe_path(root, entry["path"])
        except ValueError as exc:
            blocked.append(str(exc))
            continue
        relative = path.relative_to(root.resolve()).as_posix()
        recorded = entry["recorded_sha256"]
        current = _checkout_bytes(root, relative, None)
        forced = _checkout_bytes(root, relative, "false")
        worktree = path.read_bytes() if path.is_file() else None
        checkout_sha = _sha256_bytes(current) if current is not None else None
        forced_sha = _sha256_bytes(forced) if forced is not None else None
        if current is None:
            classification = "not_in_head"
        elif checkout_sha == recorded:
            classification = "reproducible"
        elif forced_sha == recorded:
            classification = "eol_drift"
        else:
            classification = "content_drift"
        findings.append({
            "round_ids": entry["round_ids"],
            "role": entry["role"],
            "path": relative,
            "recorded_sha256": recorded,
            "checkout_sha256": checkout_sha,
            "forced_lf_sha256": forced_sha,
            "worktree_sha256": _sha256_bytes(worktree) if worktree is not None else None,
            "worktree_matches_recorded": worktree is not None and _sha256_bytes(worktree) == recorded,
            "classification": classification,
        })

    counts = {name: 0 for name in CLASSIFICATIONS}
    for finding in findings:
        counts[finding["classification"]] += 1
    return {
        "schema_version": 1,
        "mode": "objective_clean_clone_reproducibility_audit",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "root": str(root),
        "ledger_path": str(ledger_path),
        "ledger_sha256": _sha256_bytes(ledger_path.read_bytes()),
        "round_filter": round_ids or [],
        "bindings_total": len(raw_bindings),
        "unique_bindings": len(findings),
        "classification_counts": counts,
        "eol_drift_paths": [item["path"] for item in findings if item["classification"] == "eol_drift"],
        "content_drift_paths": [item["path"] for item in findings if item["classification"] == "content_drift"],
        "not_in_head_paths": [item["path"] for item in findings if item["classification"] == "not_in_head"],
        "findings": findings,
        "blocked_reasons": blocked,
        "note": (
            "checkout_sha256 使用当前 git 配置（未覆盖 core.autocrlf）；"
            "forced_lf_sha256 使用 -c core.autocrlf=false。两者都是 git cat-file --filters 的实测输出，"
            "不是推断。"
        ),
    }


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(description="只读预检：账本登记哈希在干净克隆上是否可复现")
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
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("mode=objective_clean_clone_reproducibility_audit")
        print(f"bindings_total={report['bindings_total']}")
        print(f"unique_bindings={report['unique_bindings']}")
        for name in CLASSIFICATIONS:
            print(f"classification_{name}={report['classification_counts'][name]}")
        for item in report["findings"]:
            if item["classification"] == "reproducible":
                continue
            print(
                "finding "
                f"classification={item['classification']} role={item['role']} "
                f"rounds={','.join(item['round_ids'])} path={item['path']}"
            )
        for reason in report["blocked_reasons"]:
            print(f"blocked_reason={reason}")

    if report["blocked_reasons"]:
        return 2
    return 1 if report["classification_counts"]["reproducible"] != report["unique_bindings"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
