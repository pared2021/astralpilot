import cv2, hashlib, json
from pathlib import Path
import numpy as np
ROOT = Path('.').resolve()
man = json.loads((ROOT/'data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
label_by_path = {str(Path(f['path']).resolve()).lower(): f['label'] for f in man['frames']}
travel = [f['path'] for f in man['frames'] if f['label']=='travel_stories']
CORPUS_DIRS = ['data/reports/objective_rounds/objective_011_final_handoff/live_session','data/real_frames','data/real_captures','data/user_provided_real','data/user_screenshot_imports']
seen = {}
for rel in CORPUS_DIRS:
    b = ROOT/rel
    if not b.exists(): continue
    for p in sorted(b.rglob('*.png')):
        seen.setdefault(hashlib.sha256(p.read_bytes()).hexdigest(), p)
print('corpus', len(seen))

cands = json.load(open('data/reports/round30/_travel_tile_candidates.json',encoding='utf-8'))
# 去重：同一位置保留 std 最小的一个；限制总数
seen_pos = set()
uniq = []
for c in sorted(cands, key=lambda z: z['std']):
    x,y,w,h = c['rect']
    key = (x//12, y//12, w, h)
    if key in seen_pos: continue
    seen_pos.add(key)
    uniq.append(c)
    if len(uniq) >= 24: break
print('unique candidates', len(uniq))

src_path = [p for p in travel if p.endswith('event_00.png')][0]
src = cv2.imread(src_path, cv2.IMREAD_GRAYSCALE)

def roi_score(tpl, gray, rect, pad=30):
    x,y,w,h = rect
    x0=max(0,x-pad); y0=max(0,y-pad); x1=min(gray.shape[1], x+w+pad); y1=min(gray.shape[0], y+h+pad)
    roi = gray[y0:y1, x0:x1]
    if roi.shape[0] < tpl.shape[0] or roi.shape[1] < tpl.shape[1]: return 0.0
    return float(cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED).max())

rows = []
for c in uniq:
    x,y,w,h = c['rect']
    tpl = src[y:y+h, x:x+w]
    if tpl.std() < 6: continue
    pos, neg = [], []
    for digest, path in seen.items():
        im = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        if im is None: continue
        s = round(roi_score(tpl, im, c['rect']), 4)
        lab = label_by_path.get(str(path.resolve()).lower())
        (pos if lab=='travel_stories' else neg).append((s, path.name, lab))
    pos.sort(); neg.sort(reverse=True)
    pmin = pos[0][0]; nmax = neg[0][0]
    rows.append({'rect': c['rect'], 'std': c['std'], 'pos_min': pmin, 'pos_max': pos[-1][0],
                 'neg_max': nmax, 'margin': round(pmin-nmax,4),
                 'pos_below_085': sum(1 for p in pos if p[0] < 0.85),
                 'neg_top': [(n[1], n[0], n[2]) for n in neg[:3]]})
    print(c['rect'], 'std', c['std'], 'pos_min', pmin, 'neg_max', nmax, 'margin', round(pmin-nmax,4), 'below.85', rows[-1]['pos_below_085'])
rows.sort(key=lambda r: (-r['margin'], r['pos_below_085']))
json.dump(rows, open('data/reports/round30/_travel_tile_scores.json','w',encoding='utf-8'), ensure_ascii=False, indent=1)