"""round14 证据哈希清单（SHA-256）。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

FILES = [
    "tests/test_real_login_anchor.py",
    "data/reports/round13/_probe_crops.py",
    "data/reports/round13/_probe_crops.json",
    "data/reports/round13/screens_regenerated.yaml",
    "data/reports/round13/freeze_proposal_v2.json",
    "data/reports/round13/report.md",
    "data/reports/round13/round13_state.json",
    "data/reports/round14/plan.md",
    "data/reports/round14/report.md",
    "data/reports/round14/round14_state.json",
    "data/reports/round14/screens_regen_diff.json",
    "data/reports/round14/clean_clone_comparison.json",
    "data/reports/round14/full_regression.log",
    "data/reports/round14/full_regression.junit.xml",
    "data/reports/round14/build_screen_graph.log",
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    files = {}
    for rel in FILES:
        path = ROOT / rel
        if path.exists():
            files[rel] = sha256(path)
    out = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "algorithm": "SHA-256",
        "files": files,
    }
    dest = ROOT / "data" / "reports" / "round14" / "evidence_hashes.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"files": len(files)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())