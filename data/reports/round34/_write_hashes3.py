import hashlib, json
from pathlib import Path
ROOT = Path(r'D:/xiix')
r34 = ROOT/'data/reports/round34'
p = r34/'evidence_hashes.json'
out = json.loads(p.read_text(encoding='utf-8'))
extra = [
 'data/reports/round34/product_policy_latency.json',
 'data/reports/round34/_product_policy_latency.py',
 'data/reports/round34/_probe_latency.py',
 'data/reports/round34/_probe_latency_ab.py',
 'data/reports/round34/verify_brief.json',
 'data/reports/round34/_write_verify_brief.py',
 'data/reports/round34/_backfill2.py',
 'data/reports/round34/_patch_report2.py',
 'data/reports/round34/_write_hashes2.py',
 'data/reports/round34/_state_py_round34_backup.py',
 'data/reports/round34/_probe_mini_eval_after.json',
 'data/reports/round34/_probe_nn_only_rejection.py',
 'data/reports/round34/_probe_negctl_binding_check2.py',
 'data/reports/round34/_probe_041_recover.py',
 'data/reports/round34/_probe_005_precedent.py',
 'data/reports/round34/_probe_recover2.py',
 'data/reports/round34/_probe_recover3.py',
 'data/reports/round34/_probe_final_recovery.py',
 'data/reports/round34/_probe_watermark_recovery.py',
 'data/reports/round34/_probe_wm_strip.py',
 'data/reports/round34/_probe_nn_separability.py',
 'data/reports/round34/_probe_login_overlap2.py',
 'data/reports/round34/_probe_zero_evidence.py',
 'data/reports/round34/_probe_nnonly_dist.py',
 'data/reports/round34/_probe_fast_zero.py',
 'data/reports/round34/_probe_compare_eval.py',
 'data/reports/round34/_probe_compare_fast.py',
 'data/reports/round34/_probe_audit_detail.py',
 'data/reports/round34/_probe_final_facts.py',
 'data/reports/round34/_probe_handoff_ledger.py',
 'data/reports/round34/_probe_path_match.py',
 'data/reports/round34/_probe_ledger_line.py',
 'data/reports/round34/_probe_commit_list.py',
 'data/reports/round34/_probe_state_head.py',
 'data/reports/round34/_probe_evidence_hashes.py',
 'data/reports/round34/_probe_junit.py',
 'data/reports/round34/_probe_report_selfcheck.py',
 'data/reports/round34/_patch_test_ledger.py',
 'data/reports/round34/_patch_test_completion.py',
 'data/reports/round34/_patch_test_completion2.py',
 'data/reports/round34/_patch_test_completion3.py',
 'data/reports/round34/_patch_report.py',
 'data/reports/round34/_patch_freeze.py',
 'data/reports/round34/_patch_project_state.py',
 'data/reports/round34/_patch_ledger_041.py',
 'data/reports/round34/_patch_ledger_034.py',
 'data/reports/round34/_materialize_041_snapshot.py',
 'data/reports/round34/_materialize_041_snapshot.py',
]
added = 0
for rel in extra:
    p2 = ROOT/rel
    if p2.is_file() and rel not in out['artifacts']:
        out['artifacts'][rel] = {'sha256': hashlib.sha256(p2.read_bytes()).hexdigest(), 'bytes': p2.stat().st_size}
        added += 1
p.write_text(json.dumps(out, ensure_ascii=False, indent=2)+chr(10), encoding='utf-8')
print('evidence_hashes entries:', len(out['artifacts']), '(added', added, ')')
