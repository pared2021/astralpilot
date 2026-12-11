import hashlib, json
from pathlib import Path

ROOT = Path('.').resolve()
OUT = ROOT/'data/reports/round33'

files = [
    'plan.md', 'report.md', 'round33_state.json',
    '_probe_three_paths.py', '_probe_tamper.py', '_probe_engine_guard.py',
    '_probe_final33.py', '_probe_fixed_clicks.py', '_probe_advance_risk.py',
    '_probe_planner_action.py', '_probe_planner_path.py',
    '_probe_guard_regression.py', '_probe_login_node.py', '_probe_login_variants.py',
    '_probe_audit.py',
    'task_dryruns.log', 'full_regression.log', 'full_regression.junit.xml',
]
rows = {}
for name in files:
    p = OUT/name
    if not p.exists():
        rows[name] = {'status': 'missing'}
        continue
    data = p.read_bytes()
    rows[name] = {'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}

src = {}
for rel in ['astralpilot/tasks/common.py', 'astralpilot/cognition/planner.py',
            'astralpilot/runtime/engine.py', 'assets/screens/screens.yaml',
            'scripts/build_screen_graph.py', 'tests/test_irreversible_click_guard.py',
            'tests/test_confirm_dialog_guard.py',
            'data/reports/round13/freeze_proposal_v2.json']:
    data = (ROOT/rel).read_bytes()
    src[rel] = {'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}

out = {'schema_version': 1, 'round_id': 'round33', 'hash_algorithm': 'sha256',
       'artifacts': rows, 'sources': src}
(OUT/'evidence_hashes.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
missing = [k for k, v in rows.items() if v.get('status') == 'missing']
print('artifacts hashed:', len(rows)-len(missing), 'missing:', missing)
for k in sorted(src):
    print(' ', k, src[k]['sha256'][:16])
