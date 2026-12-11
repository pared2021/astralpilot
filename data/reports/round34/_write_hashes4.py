import hashlib, json
from pathlib import Path
ROOT = Path(r'D:/xiix')
r34 = ROOT/'data/reports/round34'
p = r34/'evidence_hashes.json'
out = json.loads(p.read_text(encoding='utf-8'))
drop = ['data/reports/round34/login_compare.png', 'data/reports/round34/_state_py_round34_backup.py']
for d in drop:
    out['artifacts'].pop(d, None)
# 补上遗漏的
for rel in ['data/reports/round34/eval_weak_206_after_reject_nn_only.json',
            'data/reports/round34/full_regression.junit.xml',
            'data/reports/round34/product_policy_latency.json']:
    f = ROOT/rel
    if f.is_file():
        out['artifacts'][rel] = {'sha256': hashlib.sha256(f.read_bytes()).hexdigest(), 'bytes': f.stat().st_size}
p.write_text(json.dumps(out, ensure_ascii=False, indent=2)+chr(10), encoding='utf-8')
print('entries', len(out['artifacts']))
