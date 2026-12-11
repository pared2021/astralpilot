import hashlib, json
from pathlib import Path
ROOT = Path(r'D:/xiix')
p = ROOT/'data/reports/round34/evidence_hashes.json'
out = json.loads(p.read_text(encoding='utf-8'))
stale = []
for rel, meta in out['artifacts'].items():
    f = ROOT/rel
    if not f.is_file():
        stale.append((rel, 'MISSING'))
        continue
    cur = hashlib.sha256(f.read_bytes()).hexdigest()
    if cur != meta['sha256']:
        stale.append((rel, 'CHANGED'))
print('清单条目', len(out['artifacts']), '| 与当前文件不一致:', len(stale))
for rel, why in stale:
    print('  ', why, rel)
