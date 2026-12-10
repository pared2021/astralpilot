"""round26 证据哈希清单（SHA-256）。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

FILES = [
    "astralpilot/tasks/base.py",
    "astralpilot/tasks/common.py",
    "astralpilot/runtime/engine.py",
    "astralpilot/gui/task_dryrun.py",
    "astralpilot/gui/first_screen.py",
    "tests/test_ambiguity_refusal.py",
    "tests/test_refusal_visibility.py",
    "tests/test_control_refusal_event.py",
    "data/reports/round26/plan.md",
    "data/reports/round26/report.md",
    "data/reports/round26/round26_state.json",
    "data/reports/round26/mock_dryruns.log",
    "data/reports/round26/full_regression.log",
    "data/reports/round26/full_regression.junit.xml",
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
    out = {"generated_at": datetime.now(timezone.utc).isoformat(), "algorithm": "SHA-256", "files": files}
    dest = ROOT / "data/reports/round26/evidence_hashes.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"files": len(files)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())