import hashlib, json
from pathlib import Path
ROOT = Path(r'D:/xiix')
r34 = ROOT/'data/reports/round34'
def sha(rel):
    p = ROOT/rel
    return hashlib.sha256(p.read_bytes()).hexdigest()
names = [
    'plan.md', 'report.md', 'round34_state.json',
    '_materialize_041_snapshot.py', '_probe_negctl_binding_check2.py',
    '_probe_compare_eval.py', '_probe_compare_fast.py',
    '_probe_watermark_recovery.py', '_probe_recover3.py', '_probe_041_recover.py',
    '_probe_mini_manifest.json', '_probe_mini_eval.json', '_probe_mini_eval_after.json',
    'eval_weak_206_after_reject_nn_only.json', '_probe_weak_fast_path_r34.json',
    'ledger_evidence_binding_check.json', 'ledger_binding_check_stdout.txt',
    'full_regression.log', 'full_regression.junit.xml',
]
arts = {}
for n in names:
    p = r34/n
    if p.is_file():
        arts[n] = {'sha256': sha('data/reports/round34/'+n), 'bytes': p.stat().st_size}
for rel in ['astralpilot/cognition/state.py', 'scripts/audit_objective_rounds.py',
            'scripts/check_ledger_evidence_binding.py',
            'data/reports/objective_rounds.jsonl',
            'data/reports/objective_rounds/objective_041_clean_clone_verification/snapshot_final/scripts/capture_real_frame.py',
            'tests/test_nn_only_rejection.py', 'tests/test_audit_unrecoverable_policy.py',
            'tests/test_check_ledger_evidence_binding.py',
            'tests/test_audit_objective_rounds.py', 'tests/test_objective_completion_audit.py',
            '.qoder/skills/ledger-evidence-binding/SKILL.md']:
    p = ROOT/rel
    if p.is_file():
        arts[rel] = {'sha256': sha(rel), 'bytes': p.stat().st_size}
out = {
  'schema_version': 1,
  'round_id': 'round34',
  'hash_algorithm': 'sha256',
  'artifacts': arts,
}
(r34/'evidence_hashes.json').write_text(json.dumps(out, ensure_ascii=False, indent=2)+chr(10), encoding='utf-8')
print('evidence_hashes.json written,', len(arts), 'entries')
