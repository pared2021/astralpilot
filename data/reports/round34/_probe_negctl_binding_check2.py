"""硬检查负对照（修正版）：验证检查器能抓到 3 类违规。

C1 可变活文件绑定漂移 -> 必须报 live_source_drift
C2 证据未覆盖的失配 -> 必须报 violations
C3 合法降级（有独立证据逐路径确认）-> 不得报违规
"""
import json, shutil, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(r"D:/xiix")
LEDGER = ROOT/"data/reports/objective_rounds.jsonl"
orig = LEDGER.read_bytes()

def run(work):
    out = work/"check.json"
    r = subprocess.run(
        [sys.executable, str(ROOT/"scripts/check_ledger_evidence_binding.py"),
         "--root", str(work), "--out", str(out)],
        capture_output=True,
    )
    return r.returncode, json.loads(out.read_text(encoding="utf-8"))

# ---------- C1: 活文件绑定漂移 ----------
tmp1 = Path(tempfile.mkdtemp(prefix="r34_c1_")); work = tmp1/"repo"
(work/"data/reports/objective_rounds").mkdir(parents=True); (work/"scripts").mkdir(parents=True)
led = work/"data/reports/objective_rounds.jsonl"; led.write_bytes(orig)
live = work/"scripts/live_example.py"; live.write_text("V1\n", encoding="utf-8")
recs = [json.loads(l) for l in led.read_text(encoding="utf-8").splitlines() if l.strip()]
recs[1]["artifacts"].append({"path": "scripts/live_example.py", "role": "code", "sha256": "0"*64})
led.write_text("".join(json.dumps(r, ensure_ascii=False)+"\n" for r in recs), encoding="utf-8")
code1, data1 = run(work)
print("C1 exit:", code1, "| live_source_drift:", len(data1["live_source_drift"]), "| passed:", data1["passed"])
assert code1 == 1 and len(data1["live_source_drift"]) == 1 and data1["passed"] is False
shutil.rmtree(tmp1, ignore_errors=True)

# ---------- C2: 无证据覆盖的失配 ----------
tmp2 = Path(tempfile.mkdtemp(prefix="r34_c2_")); work = tmp2/"repo"
(work/"data/reports/objective_rounds").mkdir(parents=True); (work/"data/reports/handoff").mkdir(parents=True)
led = work/"data/reports/objective_rounds.jsonl"; led.write_bytes(orig)
# 把 objective_034 的证据文件换成"不覆盖该路径"的
ev = work/"data/reports/objective_rounds/objective_036_evidence_recoverability/evidence.json"
ev.parent.mkdir(parents=True, exist_ok=True)
ev.write_text(json.dumps({"unrecoverable_paths": ["data/reports/other.md"]}), encoding="utf-8")
recs = [json.loads(l) for l in led.read_text(encoding="utf-8").splitlines() if l.strip()]
for r in recs:
    if r.get("round_id") == "objective_034_independent_reverify":
        r["legacy_evidence_path"] = "data/reports/objective_rounds/objective_036_evidence_recoverability/evidence.json"
led.write_text("".join(json.dumps(r, ensure_ascii=False)+"\n" for r in recs), encoding="utf-8")
code2, data2 = run(work)
print("C2 exit:", code2, "| violations:", len(data2["violations"]), "| passed:", data2["passed"])
assert code2 == 1 and len(data2["violations"]) >= 1 and data2["passed"] is False
shutil.rmtree(tmp2, ignore_errors=True)

# ---------- C3: 合法降级不得报违规（真实仓库形态） ----------
code3, data3 = run(ROOT)
print("C3 exit:", code3, "| violations:", len(data3["violations"]), "| downgraded:", len(data3["unrecoverable_downgraded"]))
assert code3 == 0 and not data3["violations"] and len(data3["unrecoverable_downgraded"]) == 2
print("负对照全部成立")
