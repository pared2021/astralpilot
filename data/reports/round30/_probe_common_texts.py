import json, re, collections
from pathlib import Path
corpus = json.loads(Path('data/reports/round17/corpus_titles.json').read_text(encoding='utf-8'))
man = json.loads(Path('data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
label_by_sha = {f['sha256']: f['label'] for f in man['frames']}
norm = lambda t: re.sub(r'\s+', '', t)
texts_by_sha = {r['sha256']: [norm(t['text']) for t in r['texts']] for r in corpus}
travel_sha = [f['sha256'] for f in man['frames'] if f['label']=='travel_stories']
other_sha = [f['sha256'] for f in man['frames'] if f['label']!='travel_stories']
print('travel', len(travel_sha), 'other-labeled', len(other_sha))

common = None
for s in travel_sha:
    st = set(texts_by_sha.get(s, []))
    common = st if common is None else (common & st)
common = sorted(common)
print('travel 全部帧都出现的文本条数:', len(common))

other_counter = collections.Counter()
for s in other_sha:
    for t in set(texts_by_sha.get(s, [])):
        other_counter[t] += 1
rows = []
for t in common:
    rows.append((other_counter.get(t, 0), t))
rows.sort()
for c, t in rows:
    print(f'  非travel帧出现次数={c:3d}  {t}')