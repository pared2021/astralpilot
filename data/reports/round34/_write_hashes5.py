import hashlib, json
from pathlib import Path
ROOT = Path(r'D:/xiix')
p = ROOT/'data/reports/round34/evidence_hashes.json'
out = json.loads(p.read_text(encoding='utf-8'))
for rel in ['data/reports/objective_completion_audit/report.json',
            'data/reports/objective_completion_audit/run.json',
            'data/reports/objective_completion_audit/pytest.log']:
    f = ROOT/rel
    out['artifacts'][rel] = {'sha256': hashlib.sha256(f.read_bytes()).hexdigest(), 'bytes': f.stat().st_size}
p.write_text(json.dumps(out, ensure_ascii=False, indent=2)+chr(10), encoding='utf-8')
print('entries', len(out['artifacts']))
