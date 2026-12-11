import json
from pathlib import Path
ROOT = Path(r"D:/xiix")
recs = [json.loads(l) for l in (ROOT/"data/reports/objective_rounds.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
r34 = next(r for r in recs if r.get("round_id") == "objective_034_independent_reverify")
print("policy:", r34["artifact_hash_policy"])
print("evidence_path:", r34.get("legacy_evidence_path"))
verdict = json.loads((ROOT/r34["legacy_evidence_path"]).read_text(encoding="utf-8"))
print()
print("证据文件 unrecoverable_paths:")
for p in verdict["unrecoverable_paths"]:
    print("   ", repr(p))
print()
print("账本里的路径:")
print("   report_path:", repr(r34["report_path"]))
for a in r34["artifacts"]:
    print("   artifact:", repr(a["path"]))
