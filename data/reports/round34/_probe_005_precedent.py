import hashlib, json, subprocess
from pathlib import Path
ROOT = Path(r"D:/xiix")
led = ROOT/"data/reports/objective_rounds.jsonl"
recs = [json.loads(l) for l in led.read_text(encoding="utf-8").splitlines() if l.strip()]
by_id = {r["round_id"]: r for r in recs if r.get("round_id")}
r41 = by_id["objective_041_clean_clone_verification"]
print("=== objective_041 artifacts ===")
for a in r41["artifacts"]:
    print("  ", a["role"], a["path"], (a.get("sha256") or "None")[:16])
print()
r05 = by_id["objective_005_model_trusted_binding"]
print("=== objective_005 (round06 不可变快照先例) ===")
for a in r05["artifacts"][:4]:
    print("  ", a["role"], a["path"], (a.get("sha256") or "None")[:16])
print("  note:", r05.get("artifact_reference_note"))
print()
print("=== 快照文件是否入库 ===")
for p in ["data/reports/objective_rounds/objective_005_model_trusted_binding/snapshot_round17/scripts/evaluate_real_samples.py",
          "data/reports/objective_rounds/objective_005_model_trusted_binding/snapshot_round17/pyproject.toml"]:
    f = ROOT/p
    ok = f.is_file()
    tr = subprocess.run(["git","-C",str(ROOT),"ls-files","--error-unmatch",p],capture_output=True)
    print("  ", p.split("/")[-1], "exists:", ok, "tracked:", tr.returncode == 0,
          "sha:", (hashlib.sha256(f.read_bytes()).hexdigest()[:16] if ok else "-"))
print()
print("=== objective_034 artifacts ===")
r34 = by_id["objective_034_independent_reverify"]
for a in r34["artifacts"]:
    print("  ", a["role"], a["path"], (a.get("sha256") or "None")[:16])
