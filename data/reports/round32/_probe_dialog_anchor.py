import cv2, hashlib, json
from pathlib import Path
import numpy as np
ROOT = Path('.').resolve()
man = json.loads((ROOT/'data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
label_by_path = {str(Path(f['path']).resolve()).lower(): f['label'] for f in man['frames']}
target_name = 'm2_01_confirm.png'
CORPUS_DIRS = ['data/reports/objective_rounds/objective_011_final_handoff/live_session','data/real_frames','data/real_captures','data/user_provided_real','data/user_screenshot_imports']
seen = {}
for rel in CORPUS_DIRS:
    b = ROOT/rel
    if not b.exists(): continue
    for p in sorted(b.rglob('*.png')):
        seen.setdefault(hashlib.sha256(p.read_bytes()).hexdigest(), p)
src_path = [f['path'] for f in man['frames'] if Path(f['path']).name == target_name][0]
src = cv2.imread(src_path, cv2.IMREAD_GRAYSCALE)
print('corpus', len(seen), 'source', Path(src_path).name)

def roi_score(t, gray, r, pad=30):
    x,y,w,h = r
    x0=max(0,x-pad); y0=max(0,y-pad); x1=min(gray.shape[1], x+w+pad); y1=min(gray.shape[0], y+h+pad)
    roi = gray[y0:y1, x0:x1]
    if roi.shape[0] < t.shape[0] or roi.shape[1] < t.shape[1]: return 0.0
    return float(cv2.matchTemplate(roi, t, cv2.TM_CCOEFF_NORMED).max())

CAND = {
  'title_prompt': (920, 388, 80, 50),
  'btn_cancel':   (735, 648, 70, 46),
  'btn_confirm':  (1152, 648, 70, 46),
  'msg_delete':   (845, 505, 220, 40),
}
out = {}
for name, rect in CAND.items():
    x,y,w,h = rect
    t = src[y:y+h, x:x+w]
    if t.std() < 6:
        print(name, 'SKIP degenerate std', round(float(t.std()),2)); continue
    pos, neg = [], []
    for digest, path in seen.items():
        im = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        if im is None: continue
        s = round(roi_score(t, im, rect), 4)
        (pos if path.name == target_name else neg).append((s, path.name))
    neg.sort(reverse=True)
    pos.sort()
    pmin = pos[0][0] if pos else None; nmax = neg[0][0] if neg else None
    ok = bool(pos and neg and nmax < pmin and (pmin-nmax) >= 0.05)
    out[name] = {'rect': list(rect), 'tpl_std': round(float(t.std()),2), 'pos': pos, 'neg_max': nmax,
                 'margin': round(pmin-nmax,4) if (pos and neg) else None, 'usable': ok,
                 'neg_top5': [(n[1], n[0]) for n in neg[:5]]}
    print(f'{name}: tpl_std {float(t.std()):.1f} pos {pmin} neg_max {nmax} margin {round(pmin-nmax,4) if (pos and neg) else None} usable={ok}')
    print('     neg top5:', [(n[1], n[0]) for n in neg[:5]])
json.dump(out, open('data/reports/round32/_probe_dialog_anchor_scores.json','w',encoding='utf-8'), ensure_ascii=False, indent=1)