import json, collections
from pathlib import Path
new = json.loads(Path('data/reports/round32/eval_weak_206_after_confirm.json').read_text(encoding='utf-8'))
old = json.loads(Path('data/reports/round31/eval_weak_206_after_assign.json').read_text(encoding='utf-8'))
TRUE = {
    'dp_02_assign.png': 'assign',
    'frame_45_map_tab2.png': 'assign',
    'frame_46_map_tab3.png': 'assign',
    'frame_47_map_zoom.png': 'assign',
    'frame_12_world_initial.png': 'unknown',
    'frame_34_after_elevated_f.png': 'login',
    'm2_01_confirm.png': 'confirm_dialog',
}
def report(doc, tag):
    fr = doc['frames']
    ok_lab = sum(1 for f in fr if f['label'] == f['screen_id'])
    ok_true = 0
    wrong = []
    for f in fr:
        truth = TRUE.get(Path(f['path']).name, f['label'])
        if f['screen_id'] == truth:
            ok_true += 1
        else:
            wrong.append((f['label'], f['screen_id'], truth, Path(f['path']).name))
    print(f'{tag}:')
    print(f'   弱标签口径   : {ok_lab}/{len(fr)} = {ok_lab/len(fr):.6f}')
    print(f'   人工复核口径 : {ok_true}/{len(fr)} = {ok_true/len(fr):.6f}')
    print(f'   真模型错 {len(wrong)} 帧')
    for w in wrong: print('      ', w)
    return ok_lab, ok_true

report(old, 'BEFORE round32 (round31 基线)')
print()
report(new, 'AFTER  round32 (确认框识别+护栏)')
print()
old_by = {f['path']: f for f in old['frames']}
chg = [f for f in new['frames'] if old_by[f['path']]['screen_id'] != f['screen_id']]
print('预测变化:', len(chg))
for f in chg:
    o = old_by[f['path']]
    print(f"   {Path(f['path']).name}: {o['screen_id']} -> {f['screen_id']}  labels={ {k: round(v,3) for k,v in f['labels'].items()} }")