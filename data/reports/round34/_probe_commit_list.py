import subprocess
from pathlib import Path
ROOT = Path(r'D:/xiix')
# 本轮改动清单（严格白名单：不含继承文件）
mine = [
  'astralpilot/cognition/state.py',
  'scripts/audit_objective_rounds.py',
  'scripts/check_ledger_evidence_binding.py',
  'tests/test_nn_only_rejection.py',
  'tests/test_audit_unrecoverable_policy.py',
  'tests/test_check_ledger_evidence_binding.py',
  'tests/test_audit_objective_rounds.py',
  'tests/test_objective_completion_audit.py',
  'data/reports/objective_rounds.jsonl',
  'data/reports/objective_rounds/objective_041_clean_clone_verification/snapshot_final/scripts/capture_real_frame.py',
  'PROJECT_STATE.md',
]
out = subprocess.run(['git','-C',str(ROOT),'status','--porcelain'],capture_output=True,text=True).stdout
lines = [l for l in out.splitlines() if l.strip()]
print('全部工作树改动：')
for l in lines: print('  ', l)
print()
print('本轮白名单条目是否都在工作树里：')
for m in mine:
    hit = any(l[3:].strip().replace(chr(92),'/') == m for l in lines)
    print('  ', ('OK  ' if hit else 'MISS'), m)
