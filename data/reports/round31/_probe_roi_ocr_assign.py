import json, sys, time, collections
from pathlib import Path
ROOT = Path('.').resolve()
sys.path.insert(0, str(ROOT))
import cv2
from astralpilot.core.types import Frame, Rect
from astralpilot.perception.ocr import OcrConfig, OcrEngine

man = json.loads((ROOT/'data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
REGION = Rect(100, 40, 600, 110)
rows = []
t0 = time.perf_counter()
for f in man['frames']:
    im = cv2.imread(f['path'])
    if im is None: continue
    hits = ocr.recognize(Frame(image=im, seq=1), [REGION], force=True)
    texts = [(h.text, round(h.score,3), list(h.rect.as_tuple())) for h in hits]
    has = any('委托' in t[0] for t in texts)
    rows.append({'label': f['label'], 'name': Path(f['path']).name, 'has_weituo': has, 'texts': texts})
print('elapsed', round(time.perf_counter()-t0,1), 's for', len(rows), 'frames')
cnt = collections.Counter((r['label'], r['has_weituo']) for r in rows)
for k, v in sorted(cnt.items()): print('  ', k, v)
hits = [r for r in rows if r['has_weituo']]
print('frames with 委托 in assign title region:', len(hits))
for r in hits: print('   ', r['label'], '|', r['name'], '|', r['texts'])
json.dump(rows, open('data/reports/round31/_probe_roi_ocr_assign.json','w',encoding='utf-8'), ensure_ascii=False, indent=1)