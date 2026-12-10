"""round17 证据哈希清单（SHA-256）。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

FILES = [
    "astralpilot/cognition/state.py",
    "assets/screens/screens.yaml",
    "scripts/build_screen_graph.py",
    "scripts/ocr_corpus_titles.py",
    "scripts/build_weak_labeled_eval_set.py",
    "scripts/measure_real_fast_path.py",
    "data/reports/round13/freeze_proposal_v2.json",
    "data/reports/round17/plan.md",
    "data/reports/round17/report.md",
    "data/reports/round17/round17_state.json",
    "data/reports/round17/manifest_weak_186.json",
    "data/reports/round17/corpus_screen_groups.json",
    "data/reports/round17/_orphan_templates.json",
    "data/reports/round17/_probe_weak_fast_path.json",
    "data/reports/round17/eval_weak_206.json",
    "data/reports/round17/mock_dryruns.log",
    "data/reports/round17/full_regression.log",
    "data/reports/round17/full_regression.junit.xml",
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
    dest = ROOT / "data" / "reports" / "round17" / "evidence_hashes.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"files": len(files)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())