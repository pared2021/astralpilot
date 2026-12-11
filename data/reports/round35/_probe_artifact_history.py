#!/usr/bin/env python3
"""Second probe: how do objective_001..004 artifacts map onto git history?

For each artifact we need to know: how many distinct byte versions ever existed,
and which commits introduced them. A path with exactly ONE historical version is
provably recoverable (created in that round, never modified afterwards).
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LEDGER = ROOT / "data/reports/objective_rounds.jsonl"


def git_bytes(root: Path, *args: str) -> bytes | None:
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=False)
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

    ledger_history = [
        line for line in git_text(ROOT, "log", "--format=%H %cI %s", "--all",
                                  "--", "data/reports/objective_rounds.jsonl").splitlines() if line
    ]
    out = {"ledger_history": ledger_history, "rounds": []}
    for record in targets:
        info = {
            "round_id": record.get("round_id"),
            "sequence": record.get("sequence"),
            "report_path": record.get("report_path"),
            "artifacts": [],
        }
        for artifact in record.get("artifacts") or []:
            rel = str(artifact.get("path"))
            rows = []
            for line in git_text(ROOT, "log", "--format=%H|%cI|%s", "--all", "--", rel).splitlines():
                if not line.strip():
                    continue
                commit, date, subject = line.split("|", 2)
                blob = git_bytes(ROOT, "cat-file", "blob", f"{commit}:{rel}")
                rows.append({
                    "commit": commit,
                    "date": date,
                    "subject": subject,
                    "sha256": sha(blob) if blob is not None else None,
                })
            versions: dict[str, dict[str, Any]] = {}
            for row in rows:
                versions.setdefault(str(row["sha256"]), row)
            info["artifacts"].append({
                "path": rel,
                "role": artifact.get("role"),
                "registered_sha256": artifact.get("sha256"),
                "commit_count": len(rows),
                "distinct_versions": len(versions),
                "versions": [
                    {
                        "sha256": key,
                        "first_commit": value["commit"],
                        "first_date": value["date"],
                        "subject": value["subject"],
                        "bytes": None,
                    }
                    for key, value in versions.items()
                ],
                "history": rows,
            })
        out["rounds"].append(info)
    dest = ROOT / "data/reports/round35/_probe_artifact_history.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("LEDGER HISTORY:")
    for line in ledger_history:
        print("  ", line[:120])
    for info in out["rounds"]:
        print(info["round_id"])
        for art in info["artifacts"]:
            print(f"   {art['path']:<60} commits={art['commit_count']:<3} versions={art['distinct_versions']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
