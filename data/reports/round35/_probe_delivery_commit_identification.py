#!/usr/bin/env python3
"""Locate the delivery commit of each historical objective round by its REGISTERED report hash.

Oracle: the ledger already carries report_sha256 for every round. If exactly one
commit in the repository contains a blob whose sha256 equals that registered value,
then that commit is the cryptographic proof of which delivery state the round
produced (the report is the round's own artifact, hashed at registration time).
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LEDGER = ROOT / "data/reports/objective_rounds.jsonl"


def git_bytes(root: Path, *args: str) -> bytes | None:
    result = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, check=False
    )
    if result.returncode != 0:
        return None
    return result.stdout


def git_text(root: Path, *args: str) -> str:
    data = git_bytes(root, *args)
    return data.decode("utf-8", "replace") if data is not None else ""


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> int:
    records = []
    for line in LEDGER.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            if row.get("record_type") == "round":
                records.append(row)
    targets = [r for r in records if int(r.get("sequence") or 0) in (1, 2, 3, 4)]
    commits = [
        c for c in git_text(ROOT, "rev-list", "--all").split() if c
    ]
    out = {"root": str(ROOT), "commits_scanned": len(commits), "rounds": []}
    for record in targets:
        report_rel = str(record.get("report_path") or "")
        expected = str(record.get("report_sha256") or "")
        matches = []
        for commit in commits:
            blob = git_bytes(ROOT, "cat-file", "blob", f"{commit}:{report_rel}")
            if blob is not None and sha(blob) == expected:
                matches.append(commit)
        info = {
            "round_id": record.get("round_id"),
            "sequence": record.get("sequence"),
            "report_path": report_rel,
            "registered_report_sha256": expected,
            "delivery_commits": matches,
            "current_report_matches": (
                (ROOT / report_rel).is_file() and sha((ROOT / report_rel).read_bytes()) == expected
            ),
            "artifacts": [],
        }
        if len(matches) == 1:
            commit = matches[0]
            subject = git_text(ROOT, "log", "-1", "--format=%s", commit).strip()
            date = git_text(ROOT, "log", "-1", "--format=%cI", commit).strip()
            info["delivery_commit_subject"] = subject
            info["delivery_commit_date"] = date
            for artifact in record.get("artifacts") or []:
                rel = str(artifact.get("path"))
                blob = git_bytes(ROOT, "cat-file", "blob", f"{commit}:{rel}")
                entry = {
                    "path": rel,
                    "role": artifact.get("role"),
                    "registered_sha256": artifact.get("sha256"),
                    "exists_at_commit": blob is not None,
                    "commit_sha256": sha(blob) if blob is not None else None,
                    "commit_bytes": len(blob) if blob is not None else None,
                }
                current = ROOT / rel
                if current.is_file():
                    entry["current_sha256"] = sha(current.read_bytes())
                    entry["current_differs_from_commit"] = entry["current_sha256"] != entry["commit_sha256"]
                info["artifacts"].append(entry)
        out["rounds"].append(info)
    dest = ROOT / "data/reports/round35/_probe_delivery_commit_identification.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for info in out["rounds"]:
        print(info["round_id"], "| commits:", len(info["delivery_commits"]),
              "| report_ok:", info["current_report_matches"],
              "|", info.get("delivery_commit_subject", "")[:70])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
