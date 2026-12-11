"""硬检查的负对照：把 objective_041 的工件引用改回活文件 -> 检查必须失败。

这是"检查器本身有效"的证明（不能只跑通过就当有效）。
"""
import json, shutil, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(r"D:/xiix")
LEDGER = ROOT/"data/reports/objective_rounds.jsonl"
orig = LEDGER.read_bytes()

tmp = Path(tempfile.mkdtemp(prefix="r34_negctl_"))
work = tmp/"repo"
# 只复制账本与被引用的文件，够脚本判定即可
(work/"data/reports/objective_rounds").mkdir(parents=True, exist_ok=True)
(work/"scripts").mkdir(parents=True, exist_ok=True)
ledger = work/"data/reports/objective_rounds.jsonl"
ledger.write_bytes(orig)

# 造一个"指向活文件且哈希失配"的绑定
live = work/"scripts/live_example.py"
live.write_text("VERSION 1\n", encoding="utf-8")
recs = [json.loads(l) for l in ledger.read_text(encoding="utf-8").splitlines() if l.strip()]
target = next(r for r in recs if r.get("round_id") == "objective_041_clean_clone_verification")
target["artifacts"].append({"path": "scripts/live_example.py", "role": "code", "sha256": "0"*64})
ledger.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs), encoding="utf-8")

out = tmp/"check.json"
r = subprocess.run(
    [sys.executable, str(ROOT/"scripts/check_ledger_evidence_binding.py"),
     "--root", str(work), "--out", str(out)],
    capture_output=True, text=True,
)
print("exit code:", r.returncode, "(期望 1)")
data = json.loads(out.read_text(encoding="utf-8"))
print("passed:", data["passed"], "(期望 False)")
print("live_source_drift:", len(data["live_source_drift"]), "(期望 >=1)")
print("violations:", len(data["violations"]), "(期望 >=1)")
for c in data["checks"]:
    print("  check", c["id"], "passed:", c["passed"])
    print("     ", c["detail"][:160])
shutil.rmtree(tmp, ignore_errors=True)
assert r.returncode == 1, r.returncode
assert data["passed"] is False
assert len(data["live_source_drift"]) >= 1
assert len(data["violations"]) >= 1
print("负对照成立：检查器能抓到可变活文件绑定漂移")
