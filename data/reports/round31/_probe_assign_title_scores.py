import cv2, hashlib, json
from pathlib import Path
import numpy as np
ROOT = Path('.').resolve()
man = json.loads((ROOT/'data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
assign_frames = {Path(f['path']).name for f in man['frames'] if Path(f['path']).name in {
    'dp_02_assign.png','frame_45_map_tab2.png','frame_46_map_tab3.png','frame_47_map_zoom.png'}}
CORPUS_DIRS = ['data/reports/objective_rounds/objective_011_final_handoff/live_session','data/real_frames','data/real_captures','data/user_provided_real','data/user_screenshot_imports']
seen = {}
for rel in CORPUS_DIRS:
    b = ROOT/rel
    if not b.exists(): continue
    for p in sorted(b.rglob('*.png')):
        seen.setdefault(hashlib.sha256(p.read_bytes()).hexdigest(), p)
tpl = cv2.imread(r'assets/templates/real/assign/title_real_1796936204538314500.png', cv2.IMREAD_GRAYSCALE)
rect = [100, 45, 70, 42]
print('template shape', tpl.shape, 'std', round(float(tpl.std()),2))

def roi_score(t, gray, r, pad=30):
    x,y,w,h = r
    x0=max(0,x-pad); y0=max(0,y-pad); x1=min(gray.shape[1], x+w+pad); y1=min(gray.shape[0], y+h+pad)
    roi = gray[y0:y1, x0:x1]
    if roi.shape[0] < t.shape[0] or roi.shape[1] < t.shape[1]: return 0.0
    return float(cv2.matchTemplate(roi, t, cv2.TM_CCOEFF_NORMED).max())

pos, neg = [], []
for digest, path in seen.items():
    im = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if im is None: continue
    s = round(roi_score(tpl, im, rect), 4)
    (pos if path.name in assign_frames else neg).append((s, path.name))
pos.sort(); neg.sort(reverse=True)
pmin = pos[0][0]; nmax = neg[0][0]
print('pos', pmin, '-', pos[-1][0], '| neg_max', nmax, '| margin', round(pmin-nmax,4))
print('neg top8:', [(n[1], n[0]) for n in neg[:8]])
ok = bool(pos and neg and nmax < pmin and (pmin-nmax) >= 0.05)
print('usable by round29 criterion (window >= 0.05):', ok)
print('all 4 assign frames:', [(s, n) for s, n in pos])
json.dump({'rect': rect, 'pos_min': pmin, 'pos_max': pos[-1][0], 'neg_max': nmax,
           'margin': round(pmin-nmax,4), 'usable': ok,
           'neg_top8': [(n[1], n[0]) for n in neg[:8]],
           'assign_frames': [(s, n) for s, n in pos]},
          open('data/reports/round31/_probe_assign_title_scores.json','w',encoding='utf-8'), ensure_ascii=False, indent=1)