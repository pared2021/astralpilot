import json, collections
from pathlib import Path
new = json.loads(Path('data/reports/round31/eval_weak_206_after_assign.json').read_text(encoding='utf-8'))
old = json.loads(Path('data/reports/round30/eval_weak_206_after_scoped.json').read_text(encoding='utf-8'))
def stats(doc, tag):
    fr = doc['frames']
    ok = sum(1 for f in fr if f['label']==f['screen_id'])
    print(tag, ok, '/', len(fr), '=', round(ok/len(fr),6))
    per = collections.defaultdict(lambda: [0,0])
    for f in fr:
        per[f['label']][1] += 1
        if f['label']==f['screen_id']: per[f['label']][0] += 1
    for k in sorted(per):
        c,t = per[k]
        print(f'    {k:>16} {c}/{t}' + ('' if c==t else '   <--'))
stats(old, 'BEFORE round31')
print()
stats(new, 'AFTER  round31')
old_by = {f['path']: f for f in old['frames']}
chg = [f for f in new['frames'] if old_by[f['path']]['screen_id'] != f['screen_id']]
print()
print('changed predictions:', len(chg))
for f in chg:
    o = old_by[f['path']]
    print(f"   {o['label']:>14} -> {f['screen_id']:>14}  ({Path(f['path']).name})  {'NOW CORRECT' if f['label']==f['screen_id'] else 'still wrong'}")
print()
still = [f for f in new['frames'] if f['label']!=f['screen_id']]
print('remaining errors:', len(still))
for f in still:
    print('   ', f['label'], '->', f['screen_id'], '|', Path(f['path']).name, '|', f['reason'][:55])