import json, hashlib
from pathlib import Path
ROOT = Path(r"D:/xiix")
def sha(p):
    return hashlib.sha256((ROOT/p).read_bytes()).hexdigest()
new = json.loads((ROOT/"data/reports/round34/eval_weak_206_after_reject_nn_only.json").read_text(encoding="utf-8"))
fast = json.loads((ROOT/"data/reports/round34/_probe_weak_fast_path_r34.json").read_text(encoding="utf-8"))
audit = json.loads((ROOT/"data/reports/objective_round_audit.json").read_text(encoding="utf-8"))
print("OCR path:", new["summary"]["screen_match"], "/", new["summary"]["samples"], "=", new["summary"]["screen_match_rate"])
print("fast path:", sum(v["correct_no_ocr"] for v in fast["by_label"].values()), "/", len(fast["frames"]))
print("audit:", audit["status"], json.dumps(audit["summary"], ensure_ascii=False))
print()
for p in ["astralpilot/cognition/state.py", "scripts/audit_objective_rounds.py",
          "scripts/check_ledger_evidence_binding.py",
          "data/reports/objective_rounds.jsonl",
          "data/reports/objective_rounds/objective_041_clean_clone_verification/snapshot_final/scripts/capture_real_frame.py",
          "tests/test_nn_only_rejection.py", "tests/test_audit_unrecoverable_policy.py",
          "tests/test_check_ledger_evidence_binding.py",
          "data/reports/round34/eval_weak_206_after_reject_nn_only.json",
          "data/reports/round34/ledger_evidence_binding_check.json"]:
    print(" ", sha(p)[:16], p)
