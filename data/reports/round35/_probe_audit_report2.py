#!/usr/bin/env python3
import json
from pathlib import Path
ROOT = Path(r"D:\xiix")
d = json.loads((ROOT / "data/reports/objective_completion_audit/report.json").read_text(encoding="utf-8"))
print("keys:", list(d.keys()))
for key in ("checks", "results", "process_checks"):
    if key in d:
        print(key, "len", len(d[key]))
        for c in d[key]:
            if c.get("id") in ("github_sync", "full_regression"):
                print("=" * 30, c.get("id"), c.get("status"))
                print(json.dumps(c.get("details"), ensure_ascii=False, indent=1)[:2000])
