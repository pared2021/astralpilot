import json, re, collections
from pathlib import Path

corpus = json.loads(Path('data/reports/round17/corpus_titles.json').read_text(encoding='utf-8'))
man = json.loads(Path('data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
label_by_sha = {f['sha256']: f['label'] for f in man['frames']}
name_by_sha = {f['sha256']: Path(f['path']).name for f in man['frames']}
norm = lambda t: re.sub(r'\s+', '', t)

# 删除确认弹窗的文案特征
PROBES = ['确定要删除邮件吗', '确定要删除', '删除', '提示', '取消', '确认']
print('=== 全语料里这些文案出现在哪些帧 ===')
for probe in PROBES:
    hits = []
    for row in corpus:
        for t in row['texts']:
            if norm(probe) in norm(t['text']):
                hits.append((name_by_sha.get(row['sha256'], Path(row['frame']).name),
                             label_by_sha.get(row['sha256'], 'UNLABELED'), t['text'], t['rect']))
                break
    print(f'  {probe!r}: {len(hits)} 帧')
    for h in hits[:8]:
        print('      ', h)