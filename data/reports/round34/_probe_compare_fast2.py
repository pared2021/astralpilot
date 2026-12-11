"""快路径逐帧对比（修正版：按 name + 下标对齐，检测重名）。"""
import json
from collections import Counter
from pathlib import Path

ROOT = Path(r'D:/xiix')
old = json.loads((ROOT/'data/reports/round32/_probe_weak_fast_path_r32.json').read_text(encoding='utf-8'))
new = json.loads((ROOT/'data/reports/round34/_probe_weak_fast_path_r34.json').read_text(encoding='utf-8'))
of, nf = old['frames'], new['frames']
assert len(of) == len(nf), (len(of), len(nf))
dup = Counter(f['name'] for f in nf)
dups = {k: v for k, v in dup.items() if v > 1}
print('fast path frames', len(nf), '| duplicate names:', len(dups), dups)
changed = []
oe = set(); ne = set()
for i, (a, b) in enumerate(zip(of, nf)):
    assert a['name'] == b['name'], (i, a['name'], b['name'])
    assert a['label'] == b['label'], (i, a['label'], b['label'])
    if a['screen_id'] != b['screen_id'] or a['known'] != b['known']:
        changed.append({'idx': i, 'name': b['name'], 'label': b['label'],
                        'old': (a['screen_id'], a['known']), 'new': (b['screen_id'], b['known'])})
    if a['screen_id'] != a['label']: oe.add(i)
    if b['screen_id'] != b['label']: ne.add(i)
print('correct old', len(of)-len(oe), '-> new', len(nf)-len(ne), 'of', len(nf))
print('changed frames:', len(changed))
for c in changed:
    print('   #%d %-28s label=%-14s %s -> %s' % (c['idx'], c['name'], c['label'], c['old'], c['new']))
print('known=True -> known=False:', sum(1 for c in changed if c['old'][1] and not c['new'][1]))
print('new errors:', sorted(ne-oe), 'fixed errors:', sorted(oe-ne))
