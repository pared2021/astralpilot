import hashlib, json, subprocess
from pathlib import Path
ROOT = Path(r"D:/xiix")
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()

# 1) which ledger entries register the live audit script / test with a NON-null hash
led = [json.loads(l) for l in (ROOT/"data/reports/objective_rounds.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
for target in ("scripts/audit_objective_rounds.py","tests/test_audit_objective_rounds.py","scripts/audit_objective_completion.py"):
    hits = [(r["round_id"], a["sha256"]) for r in led if r.get("record_type")=="round" for a in r.get("artifacts",[]) if a.get("path")==target]
    print("LIVE-PATH BINDINGS", target, hits)

# 2) objective_036 evidence json hash + registered
p = ROOT/"data/reports/objective_rounds/objective_036_evidence_recoverability/evidence_recoverability.json"
print("evidence_recoverability.json sha256:", sha(p))
d = json.loads(p.read_text(encoding="utf-8"))
print("  classification_counts:", d["classification_counts"])
print("  unrecoverable_paths:", d["unrecoverable_paths"])
for f in d["findings"]:
    if f["classification"] != "intact":
        print("   NONINTACT:", f["round_id"], f["role"], f["path"], f["classification"], "recorded", (f["recorded_sha256"] or "")[:12], "current", (f["current_sha256"] or "")[:12], "rev", f.get("matched_revision"))

# 3) does anything pin the ledger hash?
out = subprocess.run(["grep","-rn","objective_rounds.jsonl","--include=*.json","--include=*.md","handoff.json","github_sync.json"],cwd=str(ROOT),capture_output=True)
print("handoff/github_sync refs to ledger:", out.stdout.decode("utf-8","replace")[:1200])
