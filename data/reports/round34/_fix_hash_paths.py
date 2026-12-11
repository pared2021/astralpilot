import hashlib, json
from pathlib import Path
ROOT = Path(r'D:/xiix')
p = ROOT/'data/reports/round34/evidence_hashes.json'
out = json.loads(p.read_text(encoding='utf-8'))
fixed = 0
for rel in list(out['artifacts']):
    if rel.startswith('data/reports/round34/'):
        continue
    cand = ROOT/'data/reports/round34'/rel
    if cand.is_file():
        out['artifacts']['data/reports/round34/'+rel] = out['artifacts'].pop(rel)
        fixed += 1
p.write_text(json.dumps(out, ensure_ascii=False, indent=2)+chr(10), encoding='utf-8')
print('normalized', fixed, 'entries')
