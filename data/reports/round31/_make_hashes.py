import hashlib, json
from pathlib import Path
ROOT = Path('.').resolve()
OUT = ROOT/'data/reports/round31'
files = [
    'plan.md', 'report.md', 'round31_state.json', 'label_audit.json',
    'eval_weak_206_after_assign.json', 'eval_206_assign.log',
    '_probe_weak_fast_path_r31.json', 'fast_path_r31.log',
    '_probe_roi_ocr_assign.json', 'roi_ocr_assign.log',
    '_probe_assign_title_scores.json', '_probe_assign_anchor_scores.json',
    'anchor_assign_title.json',
    'task_dryruns.log', 'full_regression.log', 'full_regression.junit.xml',
    'assign_title_crops.png', 'assign_right_panel.png', 'regen.log',
]
rows = {}
for name in files:
    p = OUT/name
    if not p.exists():
        rows[name] = {'status': 'missing'}; continue
    data = p.read_bytes()
    rows[name] = {'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}
src = {}
for rel in ['assets/screens/screens.yaml', 'scripts/build_screen_graph.py',
            'tests/test_assign_real_anchor.py', 'data/reports/round13/freeze_proposal_v2.json',
            'assets/templates/real/index.yaml', 'assets/templates/thresholds.yaml']:
    data = (ROOT/rel).read_bytes()
    src[rel] = {'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}
out = {'schema_version': 1, 'round_id': 'round31', 'hash_algorithm': 'sha256',
       'artifacts': rows, 'sources': src}
(OUT/'evidence_hashes.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
missing = [k for k, v in rows.items() if v.get('status') == 'missing']
print('artifacts hashed:', len(rows)-len(missing), 'missing:', missing)
for k in sorted(src): print(' ', k, src[k]['sha256'][:16])