import cv2, hashlib, json, sys
from pathlib import Path
import numpy as np
ROOT = Path('.').resolve()
base = ROOT/'data/reports/objective_rounds/objective_011_final_handoff/live_session'
man = json.loads((ROOT/'data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
label_by_path = {str(Path(f['path']).resolve()).lower(): f['label'] for f in man['frames']}
CORPUS_DIRS = ['data/reports/objective_rounds/objective_011_final_handoff/live_session','data/real_frames','data/real_captures','data/user_provided_real','data/user_screenshot_imports']
seen = {}
for rel in CORPUS_DIRS:
    b = ROOT/rel
    if not b.exists(): continue
    for p in sorted(b.rglob('*.png')):
        seen.setdefault(hashlib.sha256(p.read_bytes()).hexdigest(), p)
print('corpus frames', len(seen))

def roi_score(tpl, gray, rect, pad=30):
    x,y,w,h = rect
    x0=max(0,x-pad); y0=max(0,y-pad); x1=min(gray.shape[1], x+w+pad); y1=min(gray.shape[0], y+h+pad)
    roi = gray[y0:y1, x0:x1]
    if roi.shape[0] < tpl.shape[0] or roi.shape[1] < tpl.shape[1]: return 0.0
    return float(cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED).max())

CANDIDATES = {
  'icon_norm':   {'rect':[42,22,58,86],  'src':'event_00.png'},
  'icon_small':  {'rect':[45,35,40,45],  'src':'event_00.png'},
  'text_norm':   {'rect':[99,36,90,30],  'src':'event_00.png'},
  'text_big':    {'rect':[97,34,92,38],  'src':'se_05.png'},
  'icon_big':    {'rect':[40,20,62,92],  'src':'se_05.png'},
  'cur_title':   {'rect':[40,20,320,90], 'src':'event_00.png'},
}
out = {}
for name, spec in CANDIDATES.items():
    src = cv2.imread(str(base/spec['src']))
    x,y,w,h = spec['rect']
    tpl = cv2.cvtColor(src[y:y+h, x:x+w], cv2.COLOR_BGR2GRAY)
    pos, neg = [], []
    for digest, path in seen.items():
        im = cv2.imread(str(path))
        if im is None: continue
        g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
        s = round(roi_score(tpl, g, spec['rect']), 4)
        lab = label_by_path.get(str(path.resolve()).lower())
        (pos if lab=='travel_stories' else neg).append((s, path.name, lab))
    pos.sort(); neg.sort(reverse=True)
    pmin = pos[0][0] if pos else None; pmax = pos[-1][0] if pos else None
    nmax = neg[0][0] if neg else None
    below = [p for p in pos if p[0] < 0.9]
    out[name] = {'rect': spec['rect'], 'src': spec['src'], 'pos_min': pmin, 'pos_max': pmax, 'neg_max': nmax,
                 'margin': round(pmin-nmax,4) if (pos and neg) else None,
                 'pos_below_0.9': [(p[1],p[0]) for p in below],
                 'neg_top5': [(n[1],n[0],n[2]) for n in neg[:5]]}
    print(name, 'pos', pmin, '-', pmax, '| neg_max', nmax, '| margin', out[name]['margin'], '| below0.9', len(below))
Path('data/reports/round30/_probe_travel_candidates.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')