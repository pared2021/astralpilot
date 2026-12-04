"""证据入库与换行策略影响评估（只读）。

为什么需要它：第 37 轮测出 422 个证据哈希绑定里只有 13 个能在干净克隆上复现，
但"该怎么修"取决于两个尚未裁决的策略，而它们的收益与代价都可以提前量化：

1. 换行策略：如果为这些路径固定 eol=lf，哪些绑定会从失配变成可复现，
   哪些当前可复现的绑定会反而失配。
2. 入库策略：不在 HEAD 的绑定分别被哪一条 .gitignore 规则挡住，
   每条规则挡住多少绑定、涉及多少字节。

本脚本只测量与归类，不修改任何文件，不新增 .gitattributes，不改 .gitignore。

退出码：0 模拟完成且不会破坏任何当前可复现的绑定；1 模拟显示会破坏至少一个
当前可复现的绑定（回归风险）；2 关键材料不可读（blocked）。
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

EOL_IMPACTS = (
    "stays_reproducible",
    "would_become_reproducible",
    "would_become_broken",
    "stays_broken",
    "not_in_head",
)
NOT_IN_HEAD_REASONS = ("ignored_by_rule", "untracked_not_ignored", "missing_file")
SAMPLE_LIMIT = 5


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
    prefix: tuple[str, ...] = ()
    if autocrlf is not None:
        prefix = ("-c", f"core.autocrlf={autocrlf}")
    result = _git(root, *prefix, "cat-file", "--filters", f"HEAD:{relative}")
    if result.returncode != 0:
        return None
    return result.stdout


def _ignore_rule(root: Path, relative: str) -> str | None:
    """返回 source:line:pattern 形式的规则标识；未被忽略返回 None。"""
    result = _git(root, "check-ignore", "-v", "--", relative)
    if result.returncode != 0:
        return None
    text = result.stdout.decode("utf-8", "replace").strip()
    if not text:
        return None
    return text.split("\t", 1)[0]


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
                bindings.append({"round_ids": ["meta"], "role": "objective", "path": path, "recorded_sha256": digest})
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
                bindings.append({"round_ids": [round_id], "role": role, "path": path, "recorded_sha256": digest})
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
    rule_groups: dict[str, dict[str, Any]] = {}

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
        exists = path.is_file()
        size = path.stat().st_size if exists else 0

        reason: str | None = None
        rule_key: str | None = None
        if current is None:
            eol_impact = "not_in_head"
            rule = _ignore_rule(root, relative)
            if not exists:
                reason = "missing_file"
                rule_key = "MISSING_FILE"
            elif rule is None:
                reason = "untracked_not_ignored"
                rule_key = "NOT_IGNORED"
            else:
                reason = "ignored_by_rule"
                rule_key = rule
            group = rule_groups.setdefault(rule_key, {
                "rule": rule_key,
                "reason": reason,
                "bindings": 0,
                "paths": set(),
                "total_bytes": 0,
                "samples": [],
            })
            group["bindings"] += 1
            group["paths"].add(relative)
            group["total_bytes"] += size
            if len(group["samples"]) < SAMPLE_LIMIT:
                group["samples"].append(relative)
        else:
            checkout_sha = _sha256_bytes(current)
            forced_sha = _sha256_bytes(forced) if forced is not None else None
            matches_now = checkout_sha == recorded
            matches_lf = forced_sha == recorded
            if matches_now and matches_lf:
                eol_impact = "stays_reproducible"
            elif not matches_now and matches_lf:
                eol_impact = "would_become_reproducible"
            elif matches_now and not matches_lf:
                eol_impact = "would_become_broken"
            else:
                eol_impact = "stays_broken"

        findings.append({
            "round_ids": entry["round_ids"],
            "role": entry["role"],
            "path": relative,
            "recorded_sha256": recorded,
            "eol_lf_impact": eol_impact,
            "not_in_head_reason": reason,
            "ignore_rule": rule_key,
            "worktree_exists": exists,
            "worktree_bytes": size,
        })

    impact_counts = {name: 0 for name in EOL_IMPACTS}
    for finding in findings:
        impact_counts[finding["eol_lf_impact"]] += 1

    rule_summary = sorted(
        (
            {
                "rule": item["rule"],
                "reason": item["reason"],
                "bindings": item["bindings"],
                "unique_paths": len(item["paths"]),
                "total_bytes": item["total_bytes"],
                "sample_paths": sorted(item["paths"])[:SAMPLE_LIMIT],
            }
            for item in rule_groups.values()
        ),
        key=lambda item: (-item["bindings"], item["rule"]),
    )
    reason_counts = {name: 0 for name in NOT_IN_HEAD_REASONS}
    for item in rule_summary:
        reason_counts[item["reason"]] += item["bindings"]

    return {
        "schema_version": 1,
        "mode": "objective_evidence_policy_impact_audit",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "root": str(root),
        "ledger_path": str(ledger_path),
        "ledger_sha256": _sha256_bytes(ledger_path.read_bytes()),
        "round_filter": round_ids or [],
        "bindings_total": len(raw_bindings),
        "unique_bindings": len(findings),
        "eol_lf_impact_counts": impact_counts,
        "eol_lf_would_become_reproducible_paths": [
            item["path"] for item in findings if item["eol_lf_impact"] == "would_become_reproducible"
        ],
        "eol_lf_would_become_broken_paths": [
            item["path"] for item in findings if item["eol_lf_impact"] == "would_become_broken"
        ],
        "not_in_head_reason_counts": reason_counts,
        "not_in_head_rules": rule_summary,
        "findings": findings,
        "blocked_reasons": blocked,
        "note": (
            "eol=lf 的效果用 git -c core.autocrlf=false cat-file --filters 实测近似："
            "在无其他属性时，固定 eol=lf 的检出形式等于 blob 形式。"
            "本脚本不新增 .gitattributes，也不修改 .gitignore。"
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
    parser = argparse.ArgumentParser(description="只读评估换行策略与入库策略对证据哈希绑定的影响")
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
        print("mode=objective_evidence_policy_impact_audit")
        print(f"bindings_total={report['bindings_total']}")
        print(f"unique_bindings={report['unique_bindings']}")
        for name in EOL_IMPACTS:
            print(f"eol_lf_{name}={report['eol_lf_impact_counts'][name]}")
        for name in NOT_IN_HEAD_REASONS:
            print(f"not_in_head_{name}={report['not_in_head_reason_counts'][name]}")
        for item in report["not_in_head_rules"][:15]:
            print(
                "rule "
                f"bindings={item['bindings']} paths={item['unique_paths']} "
                f"bytes={item['total_bytes']} rule={item['rule']}"
            )
        for reason in report["blocked_reasons"]:
            print(f"blocked_reason={reason}")

    if report["blocked_reasons"]:
        return 2
    return 1 if report["eol_lf_impact_counts"]["would_become_broken"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
