#!/usr/bin/env python3
import json
from pathlib import Path
ROOT = Path(r"D:\xiix")
d = json.loads((ROOT / "data/reports/objective_completion_audit/report.json").read_text(encoding="utf-8"))
checklist = d.get("checklist") or []
print("checklist len:", len(checklist), type(checklist).__name__)
for c in checklist:
    if isinstance(c, dict) and c.get("id") in ("github_sync", "full_regression"):
        print("=" * 30, c.get("id"), c.get("status"))
        print(json.dumps(c.get("details"), ensure_ascii=False, indent=1)[:1800])
