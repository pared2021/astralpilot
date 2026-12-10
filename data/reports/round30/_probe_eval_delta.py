import json, collections
from pathlib import Path
d = json.loads(Path('data/reports/round30/eval_weak_206_after_scoped.json').read_text(encoding='utf-8'))
old = json.loads(Path('data/reports/round29/eval_weak_206_after_esc.json').read_text(encoding='utf-8'))
def stats(doc, tag):
    fr = doc['frames']
    ok = sum(1 for f in fr if f['label']==f['screen_id'])
    print(tag, 'correct', ok, '/', len(fr), '=', round(ok/len(fr),6))
    per = collections.defaultdict(lambda: [0,0])
    for f in fr:
        per[f['label']][1] += 1
        if f['label']==f['screen_id']: per[f['label']][0] += 1
    for k in sorted(per):
        c,t = per[k]
        mark = '' if c==t else '   <-- '
        print(f'    {k:>16} {c}/{t}{mark}')
    return ok, len(fr)
stats(old, 'BEFORE round30')
print()
stats(d, 'AFTER  round30')
print()
newly_ok = [f for f in d['frames'] if f['label']==f['screen_id'] and
            next((o for o in old['frames'] if o['path']==f['path']), {}).get('screen_id') != f['screen_id']]
print('newly correct frames:', len(newly_ok))
for f in newly_ok: print('   ', f['label'], '|', Path(f['path']).name, '|', f['reason'][:70])
print()
still = [f for f in d['frames'] if f['label']!=f['screen_id']]
print('still wrong:', len(still))
for f in still:
    print('   ', f['label'], '->', f['screen_id'], '|', Path(f['path']).name, '|', f['reason'][:60])