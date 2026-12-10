import json, collections
from pathlib import Path
rows = json.loads(Path('data/reports/round30/_probe_roi_ocr.json').read_text(encoding='utf-8'))
tr = [r for r in rows if r['label']=='travel_stories']
print('travel frames with exact 旅情事记 token:')
c = collections.Counter()
for r in tr:
    for t in r['texts']:
        c[t[0]] += 1
for k, v in c.most_common(): print('   ', repr(k), v)
print()
print('sample per-frame texts (first 5 travel frames):')
for r in tr[:5]:
    print('  ', r['name'], r['texts'])
print()
print('non-travel frames: any text containing 旅情事记?')
hits = [(r['label'], r['name'], t) for r in rows if r['label']!='travel_stories' for t in r['texts'] if '旅情事记' in t[0]]
print('  ', len(hits), hits[:5])