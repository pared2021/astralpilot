"""round16 证据哈希清单（SHA-256）。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

FILES = [
    "scripts/cut_real_title_anchor.py",
    "scripts/build_screen_graph.py",
    "assets/screens/screens.yaml",
    "assets/templates/thresholds.yaml",
    "tests/test_real_title_anchors.py",
    "data/reports/round16/plan.md",
    "data/reports/round16/report.md",
    "data/reports/round16/round16_state.json",
    "data/reports/round16/_probe_title_ocr.json",
    "data/reports/round16/_probe_stable_texts.json",
    "data/reports/round16/_probe_title_templates.json",
    "data/reports/round16/anchor_mail_title.json",
    "data/reports/round16/anchor_daily_training_title.json",
    "data/reports/round16/anchor_daily_reward_title.json",
    "data/reports/round16/eval_clean_v2_after_titles.json",
    "data/reports/round16/eval_full_after_titles.json",
    "data/reports/round16/full_regression.log",
    "data/reports/round16/full_regression.junit.xml",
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
    dest = ROOT / "data" / "reports" / "round16" / "evidence_hashes.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"files": len(files)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())