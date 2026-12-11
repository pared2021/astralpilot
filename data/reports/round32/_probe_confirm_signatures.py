import json, re, collections
from pathlib import Path

corpus = json.loads(Path('data/reports/round17/corpus_titles.json').read_text(encoding='utf-8'))
man = json.loads(Path('data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
label_by_sha = {f['sha256']: f['label'] for f in man['frames']}
name_by_sha = {f['sha256']: Path(f['path']).name for f in man['frames']}
norm = lambda t: re.sub(r'\s+', '', t)

print('=== 共现签名：哪些帧同时出现这些词 ===')
def frames_with(tok):
    out = []
    for row in corpus:
        texts = {norm(t['text']) for t in row['texts']}
        if any(tok in t for t in texts):
            out.append((name_by_sha.get(row['sha256'], Path(row['frame']).name),
                        label_by_sha.get(row['sha256'], 'UNLABELED')))
    return out

for combo in [('提示','取消'), ('提示','确认'), ('取消','确认'), ('提示',)]:
    sets = []
    for tok in combo:
        sets.append({n for n, l in frames_with(tok)})
    inter = set.intersection(*sets) if sets else set()
    print(f'  {combo}: {len(inter)} 帧 -> {sorted(inter)[:6]}')

print()
print('=== 「提示」单独出现的帧 ===')
for n, l in frames_with('提示'):
    print('   ', n, l)
print()
print('=== 「取消」单独出现的帧 ===')
for n, l in frames_with('取消'):
    print('   ', n, l)