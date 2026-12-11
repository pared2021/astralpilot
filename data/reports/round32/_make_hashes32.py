import hashlib, json
from pathlib import Path

ROOT = Path('.').resolve()
OUT = ROOT/'data/reports/round32'

files = [
    'plan.md', 'report.md', 'round32_state.json', 'label_audit.json',
    'eval_weak_206_after_confirm.json', 'eval_206_confirm.log',
    '_probe_weak_fast_path_r32.json', 'fast_path_r32.log',
    '_probe_roi_ocr_assign.json',
    '_probe_confirm_signatures.py', '_probe_confirm_click.py', '_probe_dialog_advance.py',
    '_probe_dialog_anchor.py', '_probe_dialog_anchor_scores.json',
    '_probe_confirm_recog.py', '_probe_guard.py', '_probe_negative.py', '_probe_e2e.py',
    '_probe_eval_delta32.py', '_probe_overlay_rec.py', '_probe_fast32.py',
    'anchor_confirm_title.json', 'anchor_confirm_cancel.json',
    'task_dryruns.log', 'full_regression.log', 'full_regression.junit.xml',
    'regen.log',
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
for rel in ['astralpilot/tasks/common.py', 'assets/screens/screens.yaml',
            'scripts/build_screen_graph.py', 'tests/test_confirm_dialog_guard.py',
            'data/reports/round13/freeze_proposal_v2.json',
            'assets/templates/real/index.yaml', 'assets/templates/thresholds.yaml']:
    data = (ROOT/rel).read_bytes()
    src[rel] = {'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}

out = {'schema_version': 1, 'round_id': 'round32', 'hash_algorithm': 'sha256',
       'artifacts': rows, 'sources': src}
(OUT/'evidence_hashes.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
missing = [k for k, v in rows.items() if v.get('status') == 'missing']
print('artifacts hashed:', len(rows)-len(missing), 'missing:', missing)
for k in sorted(src):
    print(' ', k, src[k]['sha256'][:16])
