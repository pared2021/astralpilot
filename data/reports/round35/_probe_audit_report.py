#!/usr/bin/env python3
import json
from pathlib import Path
ROOT = Path(r"D:\xiix")
d = json.loads((ROOT / "data/reports/objective_completion_audit/report.json").read_text(encoding="utf-8"))
for c in d.get("checks", []):
    if c.get("id") in ("github_sync", "full_regression", "runnable_round_delivery"):
        print("=" * 30, c.get("id"), c.get("status"))
        print(json.dumps(c.get("details"), ensure_ascii=False, indent=1)[:1500])
        print("errors:", json.dumps(c.get("errors"), ensure_ascii=False)[:800])
