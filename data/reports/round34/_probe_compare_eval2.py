"""两条路径的新旧逐帧对比（修正版）。

复核指出第一版比对脚本按 **basename** 建字典 -> 语料里 3 个 frame.png 重名会被覆盖漏计。
本版按 **完整 path + 下标** 对齐，并对重名帧显式计数。
"""
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(r'D:/xiix')


def load(p):
    return json.loads((ROOT/p).read_text(encoding='utf-8'))


def compare(old_path, new_path, label):
    old = load(old_path)
    new = load(new_path)
    of = old['frames']
    nf = new['frames']
    assert len(of) == len(nf), (len(of), len(nf))
    dup = Counter(f['path'] for f in nf)
    dups = {p: c for p, c in dup.items() if c > 1}
    changed = []
    old_err = set()
    new_err = set()
    for i, (a, b) in enumerate(zip(of, nf)):
        assert a['path'] == b['path'], (i, a['path'], b['path'])
        assert a['label'] == b['label'], (i, a['label'], b['label'])
        if a['screen_id'] != b['screen_id'] or a['known'] != b['known']:
            changed.append({
                'idx': i, 'name': Path(b['path']).name, 'label': b['label'],
                'old': (a['screen_id'], a['known']), 'new': (b['screen_id'], b['known']),
                'old_reason': a.get('reason'), 'new_reason': b.get('reason'),
            })
        if a['screen_id'] != a['label']:
            old_err.add(i)
        if b['screen_id'] != b['label']:
            new_err.add(i)
    correct_old = len(of) - len(old_err)
    correct_new = len(nf) - len(new_err)
    print('===', label, '===')
    print('  frames', len(nf), '| duplicate paths:', len(dups), dups if dups else '')
    print('  correct old', correct_old, '/', len(nf), '-> new', correct_new, '/', len(nf))
    print('  changed frames:', len(changed))
    for c in changed:
        print('    #%d %-28s label=%-14s %s -> %s' % (c['idx'], c['name'], c['label'], c['old'], c['new']))
    print('  new errors:', sorted(new_err - old_err))
    print('  fixed errors:', sorted(old_err - new_err))
    print('  known=True -> known=False:', sum(1 for c in changed if c['old'][1] and not c['new'][1]))
    print()
    return changed


compare('data/reports/round32/eval_weak_206_after_confirm.json',
        'data/reports/round34/eval_weak_206_after_reject_nn_only.json', 'OCR 路径 206 帧')
compare('data/reports/round32/_probe_weak_fast_path_r32.json',
        'data/reports/round34/_probe_weak_fast_path_r34.json', '快路径 206 帧')
