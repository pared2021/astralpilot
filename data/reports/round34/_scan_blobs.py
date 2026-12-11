import hashlib, subprocess
from pathlib import Path
ROOT = Path('.').resolve()

WANT = {
    'f90cc4418a26dfeb0c1c8115290588bc175120377ea931c43101629a75f325e1': 'objective_034 report',
    'b639536f9e9a864b': 'objective_034 log',
}

# 用 git cat-file --batch-all-objects 一次性扫所有 blob（只算 hash，不打印内容）
proc = subprocess.Popen(
    ['git', 'cat-file', '--batch-all-objects', '--batch-check'],
    cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding='utf-8')
cands = []
for line in proc.stdout:
    parts = line.split()
    if len(parts) >= 3 and parts[1] == 'blob':
        try:
            size = int(parts[2])
        except ValueError:
            continue
        if 1000 <= size <= 40000:
            cands.append((parts[0], size))
proc.wait()
print('候选 blob 数:', len(cands))

hits = []
for blob, size in cands:
    b = subprocess.run(['git', 'cat-file', 'blob', blob], cwd=str(ROOT), capture_output=True)
    if b.returncode != 0:
        continue
    h = hashlib.sha256(b.stdout).hexdigest()
    if h in WANT:
        hits.append((WANT[h], blob, size))
print('命中:', hits or '无')
