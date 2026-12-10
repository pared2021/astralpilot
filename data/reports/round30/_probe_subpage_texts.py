import json, re
from pathlib import Path
corpus = json.loads(Path('data/reports/round17/corpus_titles.json').read_text(encoding='utf-8'))
man = json.loads(Path('data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
label_by_sha = {f['sha256']: f['label'] for f in man['frames']}
name_by_sha = {f['sha256']: Path(f['path']).name for f in man['frames']}
norm = lambda t: re.sub(r'\s+', '', t)
for probe in ['前往参与','活动说明','规则说明','奖励进度','进行中的委托','活动札记','活动机记','充值']:
    frames = []
    for r in corpus:
        for t in r['texts']:
            if norm(probe) in norm(t['text']):
                frames.append((name_by_sha.get(r['sha256'], r['frame'].split(chr(92))[-1]), label_by_sha.get(r['sha256'],'UNLABELED'), t['text'], t['rect']))
                break
    print('===', probe, len(frames))
    for f in frames: print('   ', f)