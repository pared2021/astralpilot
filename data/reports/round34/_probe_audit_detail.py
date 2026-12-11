import json
from pathlib import Path
ROOT = Path(r"D:/xiix")
p = ROOT / "data/reports/objective_round_audit.json"
rep = json.loads(p.read_text(encoding="utf-8"))
print("status", rep["status"], "passed", rep["passed"])
print("summary", json.dumps(rep["summary"], ensure_ascii=False))
print("ERRORS:")
for e in rep["errors"]:
    print("  -", e[:220])
print("GAPS:")
for g in rep["gaps"]:
    print("  -", g[:220])
print("NON-PASSED ROUNDS:")
for r in rep["rounds"]:
    if r["status"] != "passed":
        print(" ", r["round_id"], r["status"], "report_hash_ok", r["report_hash_ok"], "delivery", r["delivery_ok"], "closure", r["closure_ok"], "sections", r["sections_present"])
        for e in r["errors"]:
            print("      ERR", e[:200])
        for g in r["gaps"]:
            print("      GAP", g[:200])
