import hashlib, json
from pathlib import Path
ROOT = Path('.').resolve()

d = ROOT/'data/reports/objective_rounds/objective_034_independent_reverify'
print('objective_034 目录:')
for p in sorted(d.rglob('*')):
    if p.is_file():
        h = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
        head = p.read_bytes()[:120]
        print(f'   {p.relative_to(ROOT)}  {h}  bytes={p.stat().st_size}  aigc={b"AIGC:" in head}')
