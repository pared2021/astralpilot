import hashlib, json
from pathlib import Path
ROOT = Path(r'D:/xiix')
p = ROOT/'data/reports/round34/evidence_hashes.json'
out = json.loads(p.read_text(encoding='utf-8'))
out['artifacts'].pop('data/reports/round34/evidence_hashes.json', None)
out['note'] = '本清单不自指（evidence_hashes.json 自身的哈希无法自包含）。核对命令：python data/reports/round34/_probe_hash_consistency.py'
p.write_text(json.dumps(out, ensure_ascii=False, indent=2)+chr(10), encoding='utf-8')
print('entries', len(out['artifacts']))
