import json, collections
from pathlib import Path
new = json.loads(Path('data/reports/round31/eval_weak_206_after_assign.json').read_text(encoding='utf-8'))
old = json.loads(Path('data/reports/round30/eval_weak_206_after_scoped.json').read_text(encoding='utf-8'))

# round30 人工目视复核结论（本轮沿用）
TRUE = {
    'dp_02_assign.png': 'assign',
    'frame_45_map_tab2.png': 'assign',
    'frame_46_map_tab3.png': 'assign',
    'frame_47_map_zoom.png': 'assign',
    'frame_12_world_initial.png': 'unknown',
    'frame_34_after_elevated_f.png': 'login',
    'm2_01_confirm.png': 'popup',
}

def corrected(doc, tag):
    fr = doc['frames']
    ok_as_lab = sum(1 for f in fr if f['label'] == f['screen_id'])
    ok_true = 0
    wrong = []
    for f in fr:
        name = Path(f['path']).name
        truth = TRUE.get(name, f['label'])
        if f['screen_id'] == truth:
            ok_true += 1
        else:
            wrong.append((f['label'], f['screen_id'], truth, name))
    print(f'{tag}:')
    print(f'   按弱标签口径   : {ok_as_lab}/{len(fr)} = {ok_as_lab/len(fr):.6f}')
    print(f'   按人工复核标签 : {ok_true}/{len(fr)} = {ok_true/len(fr):.6f}')
    print(f'   真模型错 {len(wrong)} 帧:')
    for w in wrong: print('      ', w)
    return ok_true, len(fr)

corrected(old, 'BEFORE round31 (round30 基线)')
print()
corrected(new, 'AFTER  round31 (委托页补锚点)')