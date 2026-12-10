import json
from pathlib import Path
TRUE = {
    'dp_02_assign.png': 'assign',
    'frame_45_map_tab2.png': 'assign',
    'frame_46_map_tab3.png': 'assign',
    'frame_47_map_zoom.png': 'assign',
    'frame_12_world_initial.png': 'unknown',
    'frame_34_after_elevated_f.png': 'login',
    'm2_01_confirm.png': 'popup',
}
def load(p):
    d = json.loads(Path(p).read_text(encoding='utf-8'))
    return [(f['label'], f.get('screen_id'), TRUE.get(f['name'], f['label']), f['name']) for f in d['frames']]
before = load('data/reports/round30/_probe_weak_fast_path_r30.json')
after = load('data/reports/round31/_probe_weak_fast_path_r31.json')
for tag, rows in (('BEFORE round31', before), ('AFTER  round31', after)):
    ok_lab = sum(1 for l, p, t, n in rows if l == p)
    ok_true = sum(1 for l, p, t, n in rows if t == p)
    print(f'{tag}: weak {ok_lab}/{len(rows)} = {ok_lab/len(rows):.6f} | reviewed {ok_true}/{len(rows)} = {ok_true/len(rows):.6f}')
b = {n: p for l, p, t, n in before}
chg = [(n, b[n], p) for l, p, t, n in after if b[n] != p]
print()
print('fast-path prediction changes:', len(chg))
for n, o, a in chg:
    print(f'   {n}: {o} -> {a}')