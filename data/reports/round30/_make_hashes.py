import hashlib, json
from pathlib import Path

ROOT = Path('.').resolve()
OUT = ROOT/'data/reports/round30'

files = [
    'plan.md', 'report.md',
    'eval_weak_206_after_scoped.json', 'eval_206_scoped.log',
    'label_audit.json',
    '_probe_roi_ocr.json', '_probe_roi_ocr.py',
    '_probe_travel_tpl.py', '_probe_travel_candidates.py',
    '_probe_travel_candidates.json', '_probe_tiles.py', '_probe_tiles_visual2.py',
    '_probe_runtime_path.py', '_probe_eval_delta.py',
    'fast_path_r30.log', '_probe_weak_fast_path_r30.json',
    'task_dryruns.log',
    'full_regression.log', 'full_regression.junit.xml',
    'travel_title_crops.png', 'travel_leftlist_tiles.png',
]
rows = {}
for name in files:
    p = OUT/name
    if not p.exists():
        rows[name] = {'status': 'missing'}
        continue
    data = p.read_bytes()
    rows[name] = {
        'sha256': hashlib.sha256(data).hexdigest(),
        'bytes': len(data),
    }

src = {
    'astralpilot/cognition/screens.py': None,
    'astralpilot/cognition/state.py': None,
    'scripts/build_screen_graph.py': None,
    'scripts/audit_label_noise.py': None,
    'assets/screens/screens.yaml': None,
    'tests/test_scoped_ocr_groups.py': None,
}
for rel in src:
    p = ROOT/rel
    data = p.read_bytes()
    src[rel] = {'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}

out = {
    'schema_version': 1,
    'round_id': 'round30',
    'hash_algorithm': 'sha256',
    'artifacts': rows,
    'sources': src,
}
(OUT/'evidence_hashes.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
missing = [k for k, v in rows.items() if v.get('status') == 'missing']
print('artifacts hashed:', len(rows) - len(missing), 'missing:', missing)
for k in sorted(src):
    print(' ', k, src[k]['sha256'][:16])