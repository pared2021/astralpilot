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
d = json.loads(Path('data/reports/round31/_probe_weak_fast_path_r31.json').read_text(encoding='utf-8'))
rows = []
for f in d['frames']:
    name = f['name']
    pred = f.get('screen_id')
    lab = f['label']
    truth = TRUE.get(name, lab)
    rows.append((lab, pred, truth, name))
ok_lab = sum(1 for l, p, t, n in rows if l == p)
ok_true = sum(1 for l, p, t, n in rows if t == p)
print('无 OCR 快路径（206 帧）:')
print(f'  按弱标签口径   : {ok_lab}/{len(rows)} = {ok_lab/len(rows):.6f}')
print(f'  按人工复核标签 : {ok_true}/{len(rows)} = {ok_true/len(rows):.6f}')
wrong = [r for r in rows if r[2] != r[1]]
print(f'  真模型错 {len(wrong)} 帧:')
for w in wrong: print('    ', w)