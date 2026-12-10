"""round15 证据哈希清单（SHA-256）。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

FILES = [
    "assets/templates/thresholds.yaml",
    "tests/test_real_template_thresholds.py",
    "data/reports/round15/plan.md",
    "data/reports/round15/report.md",
    "data/reports/round15/round15_state.json",
    "data/reports/round15/_probe_no_ocr_matrix.json",
    "data/reports/round15/_probe_roi_ocr.json",
    "data/reports/round15/_probe_template_calibration.json",
    "data/reports/round15/_probe_roi_calibration.json",
    "data/reports/round15/_probe_map_title_hits.json",
    "data/reports/round15/_probe_map_title_roi.json",
    "data/reports/round15/eval_clean_v2_after_calib.json",
    "data/reports/round15/eval_full_after_calib.json",
    "data/reports/round15/full_regression.log",
    "data/reports/round15/full_regression.junit.xml",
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
    dest = ROOT / "data" / "reports" / "round15" / "evidence_hashes.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"files": len(files)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())