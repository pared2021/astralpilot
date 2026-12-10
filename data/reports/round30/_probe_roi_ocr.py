import json, sys, time
from pathlib import Path
ROOT = Path('.').resolve()
sys.path.insert(0, str(ROOT))
import cv2
from astralpilot.core.types import Frame, Rect
from astralpilot.perception.ocr import OcrConfig, OcrEngine
man = json.loads((ROOT/'data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
REGION = Rect(20, 20, 700, 120)
rows = []
t0 = time.perf_counter()
for f in man['frames']:
    im = cv2.imread(f['path'])
    if im is None: continue
    hits = ocr.recognize(Frame(image=im, seq=1), [REGION], force=True)
    texts = [(h.text, round(h.score,3), list(h.rect.as_tuple())) for h in hits]
    has = any('旅情事记' in t[0] for t in texts)
    rows.append({'label': f['label'], 'name': Path(f['path']).name, 'has_title': has, 'texts': texts})
print('elapsed', round(time.perf_counter()-t0,1), 's for', len(rows), 'frames')
import collections
cnt = collections.Counter((r['label'], r['has_title']) for r in rows)
for k, v in sorted(cnt.items()): print('  ', k, v)
by_label_has = collections.defaultdict(list)
for r in rows:
    if r['has_title']: by_label_has[r['label']].append(r['name'])
for lab, names in by_label_has.items():
    print('label', lab, 'with title:', len(names), names[:5])
json.dump(rows, open('data/reports/round30/_probe_roi_ocr.json','w',encoding='utf-8'), ensure_ascii=False, indent=1)