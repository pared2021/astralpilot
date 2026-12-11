import hashlib, subprocess
from pathlib import Path
ROOT = Path('.').resolve()

WANT = {
    'f90cc4418a26dfeb0c1c8115290588bc175120377ea931c43101629a75f325e1': 'objective_034 report',
    'b639536f9e9a864b': 'objective_034 log',
}

# 扫工作区里所有文件（跳过 .git 与大目录）
hits = []
for p in ROOT.rglob('*'):
    if not p.is_file():
        continue
    parts = set(p.relative_to(ROOT).parts)
    if '.git' in parts or 'node_modules' in parts:
        continue
    try:
        if p.stat().st_size > 2_000_000:
            continue
        h = hashlib.sha256(p.read_bytes()).hexdigest()
    except OSError:
        continue
    if h in WANT:
        hits.append((WANT[h], str(p.relative_to(ROOT)), h[:16]))
print('工作区命中:', hits or '无')

# 扫 git 历史里所有 blob
print()
print('扫 git 历史 blob...')
out = subprocess.run(['git', 'rev-list', '--objects', '--all'], cwd=str(ROOT),
                     capture_output=True, text=True, encoding='utf-8')
lines = (out.stdout or '').splitlines()
print('git 对象数:', len(lines))
found = []
import re
sha_re = re.compile(r'^[0-9a-f]{40}')
for line in lines:
    parts = line.split(' ', 1)
    if len(parts) != 2:
        continue
    blob, path = parts
    if not sha_re.match(blob):
        continue
    # 只看名字像目标文件的
    if not ('independent_reverify' in path or 'capture_real_frame' in path):
        continue
    found.append((blob, path))
print('候选 blob 数:', len(found))
for blob, path in found[:40]:
    cat = subprocess.run(['git', 'cat-file', '-p', blob], cwd=str(ROOT), capture_output=True)
    if cat.returncode != 0:
        continue
    h = hashlib.sha256(cat.stdout).hexdigest()
    mark = ''
    for want, name in WANT.items():
        if h == want:
            mark = f'  <<< MATCH {name}'
    print(f'  {blob[:10]} {h[:16]} {path}{mark}')
