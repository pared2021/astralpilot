#!/usr/bin/env python3
"""Third probe: cross-reference every null-hash artifact against the AUTHENTICATED round reports.

Chain of evidence used here:
  1. each round's report_sha256 is registered in the ledger and verified by the auditor
     (report bytes are unchanged since registration -> the report is trusted evidence);
  2. a round report enumerates the files it delivered ("主要交付" with file:line);
  3. git history shows how many distinct byte versions a path ever had.

If the LAST round (by sequence) whose report mentions a path is the round that
registered it, and the path has exactly one byte version in all of git history,
then the file's current bytes are the bytes that round produced -> recoverable.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LEDGER = ROOT / "data/reports/objective_rounds.jsonl"


def git_text(root: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=False)
    if result.returncode == 0:
        return result.stdout.decode("utf-8", "replace")
    return ""


def sha256_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    records = []
    for line in LEDGER.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            if row.get("record_type") == "round":
                records.append(row)
    records.sort(key=lambda r: int(r.get("sequence") or 0))

    reports: list[dict] = []
    for record in records:
        path = ROOT / str(record.get("report_path") or "")
        text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
        reports.append({
            "sequence": int(record.get("sequence") or 0),
            "round_id": record.get("round_id"),
            "report_path": str(record.get("report_path") or ""),
            "report_authentic": sha256_file(path) == str(record.get("report_sha256") or ""),
            "text": text,
        })

    targets = [r for r in records if int(r.get("sequence") or 0) in (1, 2, 3, 4)]
    out = {"rounds": []}
    for record in targets:
        seq = int(record.get("sequence") or 0)
        info = {"round_id": record.get("round_id"), "sequence": seq, "artifacts": []}
        for artifact in record.get("artifacts") or []:
            rel = str(artifact.get("path"))
            role = str(artifact.get("role"))
            mentioning = [
                r["sequence"] for r in reports
                if rel in r["text"] and r["report_authentic"]
            ]
            versions: set[str] = set()
            for line in git_text(ROOT, "log", "--format=%H", "--all", "--", rel).split():
                blob = subprocess.run(
                    ["git", "-C", str(ROOT), "cat-file", "blob", f"{line}:{rel}"],
                    capture_output=True, check=False,
                )
                if blob.returncode == 0:
                    versions.add(hashlib.sha256(blob.stdout).hexdigest())
            current = sha256_file(ROOT / rel)
            latest_mention = max(mentioning) if mentioning else None
            provable = (
                role in {"code", "test"}
                and artifact.get("sha256") is None
                and current is not None
                and len(versions) == 1
                and latest_mention is not None
                and latest_mention <= seq
            )
            info["artifacts"].append({
                "path": rel,
                "role": role,
                "registered_sha256": artifact.get("sha256"),
                "current_sha256": current,
                "git_versions": len(versions),
                "mentioning_rounds": mentioning,
                "latest_mention_round": latest_mention,
                "provable_same_round": provable,
            })
        out["rounds"].append(info)

    dest = ROOT / "data/reports/round35/_probe_report_cross_reference.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    total = ok = 0
    for info in out["rounds"]:
        print(info["round_id"])
        for art in info["artifacts"]:
            total += 1
            ok += int(art["provable_same_round"])
            print(f"   {art['path']:<58} role={art['role']:<4} vers={art['git_versions']:<2} "
                  f"mentions={art['mentioning_rounds']} provable={art['provable_same_round']}")
    print(f"PROVABLE {ok}/{total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
