import json, re
from pathlib import Path
corpus = json.loads(Path('data/reports/round17/corpus_titles.json').read_text(encoding='utf-8'))
man = json.loads(Path('data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
label_by_sha = {f['sha256']: f['label'] for f in man['frames']}
targets = ['旅情事记', '活动札记', '重返群星之旅', '星际和平盛典']
for t in targets:
    hits = []
    for row in corpus:
        for item in row['texts']:
            if t in item['text']:
                hits.append((row['frame'].split(chr(92))[-1], label_by_sha.get(row['sha256'], 'UNLABELED'), item['rect'], round(item['score'],3)))
                break
    print('===', t, 'frames with text:', len(hits))
    for h in hits:
        print('   ', h)