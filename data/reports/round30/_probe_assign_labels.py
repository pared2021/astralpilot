import json
from pathlib import Path
man = json.loads(Path('data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
names = ['dp_02_assign.png','frame_45_map_tab2.png','frame_46_map_tab3.png','frame_47_map_zoom.png']
for f in man['frames']:
    if Path(f['path']).name in names:
        print(f['label'], '|', Path(f['path']).name, '| evidence:', json.dumps(f['label_evidence'], ensure_ascii=False))
print()
corpus = json.loads(Path('data/reports/round17/corpus_titles.json').read_text(encoding='utf-8'))
for row in corpus:
    if Path(row['frame']).name in names:
        ts = sorted({t['text'] for t in row['texts']})
        print(Path(row['frame']).name, '->', [t for t in ts if '委托' in t or '进行中' in t])