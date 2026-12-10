import yaml
from pathlib import Path

committed_p = Path('assets/screens/screens.yaml')
regen_p = Path('data/reports/round31/screens_regenerated.yaml')
committed = yaml.safe_load(committed_p.read_text(encoding='utf-8'))
regen = yaml.safe_load(regen_p.read_text(encoding='utf-8'))

cs = committed['screens']
rs = regen['screens']

before = {k: cs[k].get('ocr_scoped_groups') for k in ('travel_stories', 'assign')}
print('BEFORE committed scoped groups:', before)

# 只把本轮相关的两个节点从生成器结果同步过来；其余 4 个节点的既有漂移**保持原样**
for sid in ('travel_stories', 'assign'):
    if 'ocr_scoped_groups' in rs[sid]:
        cs[sid]['ocr_scoped_groups'] = rs[sid]['ocr_scoped_groups']
    else:
        cs[sid].pop('ocr_scoped_groups', None)
    # 真实锚点也同步（assign 本轮新增）
    real_new = {k: v for k, v in rs[sid].get('anchors', {}).items() if k.startswith('real/')}
    for k, v in real_new.items():
        cs[sid].setdefault('anchors', {})[k] = v

committed_p.write_text(
    yaml.safe_dump(committed, committed_p.open('w', encoding='utf-8'),
                    allow_unicode=True, sort_keys=False), encoding='utf-8')

after = yaml.safe_load(committed_p.read_text(encoding='utf-8'))['screens']
print('AFTER  committed scoped groups:', {k: after[k].get('ocr_scoped_groups') for k in ('travel_stories', 'assign')})
print('assign anchors now:', {k: v for k, v in after['assign']['anchors'].items() if k.startswith('real/')})
print()
print('nodes still differing vs regenerated (应只剩既有 4 个漂移):')
diff = [k for k in set(after) | set(rs) if after.get(k) != rs.get(k)]
print(' ', sorted(diff))