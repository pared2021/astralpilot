import hashlib
from pathlib import Path
ROOT = Path('.').resolve()

CASES = [
    ('data/reports/handoff/round_summary_independent_reverify.md', 'f90cc4418a26dfeb0c1c8115290588bc175120377ea931c43101629a75f325e1'),
    ('data/reports/objective_rounds/objective_034_independent_reverify/regression_gate_blocked.md', 'b639536f9e9a864b'),
]
import subprocess
for rel, want in CASES:
    p = ROOT/rel
    raw = p.read_bytes()
    print('===', rel)
    print('   current  ', hashlib.sha256(raw).hexdigest()[:20], 'bytes', len(raw))
    # 假设：AIGC 水印头是 10 行（含前导 --- 与结尾 ---）
    lines = raw.splitlines(keepends=True)
    for skip in (9, 10, 11):
        stripped = b''.join(lines[skip:])
        h = hashlib.sha256(stripped).hexdigest()
        print(f'   strip {skip:2} lines -> {h[:20]} bytes {len(stripped)}', 'MATCH' if h == want else '')
    # 也试 git 里的版本
    blob = subprocess.run(['git', 'show', f'16ee467bfa24:{rel}'], cwd=str(ROOT), capture_output=True)
    if blob.returncode == 0:
        h = hashlib.sha256(blob.stdout).hexdigest()
        print('   git@16ee467 ', h[:20], 'bytes', len(blob.stdout), 'MATCH' if h == want else '')
    print()
