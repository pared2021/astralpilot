import cv2, hashlib, json
from pathlib import Path
import numpy as np
ROOT = Path('.').resolve()

man = json.loads((ROOT/'data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
label_by_path = {str(Path(f['path']).resolve()).lower(): f['label'] for f in man['frames']}
assign_frames = {Path(f['path']).name for f in man['frames'] if Path(f['path']).name in {
    'dp_02_assign.png','frame_45_map_tab2.png','frame_46_map_tab3.png','frame_47_map_zoom.png'}}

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

CAND = {
  'bubble': (1330, 530, 200, 60),   # 委托奖励已满 气泡
  'title':  (100, 40, 200, 60),     # 委托 标题
}
base = ROOT/'data/reports/objective_rounds/objective_011_final_handoff/live_session'
src_name = 'dp_02_assign.png'
src = cv2.imread(str(base/src_name), cv2.IMREAD_GRAYSCALE)
out = {}
for name, rect in CAND.items():
    x,y,w,h = rect
    tpl = src[y:y+h, x:x+w]
    if tpl.std() < 6:
        print(name, 'SKIP: 模板自身 std', round(float(tpl.std()),2), '(低于 min_template_std=6，运行时会被当退化模板)');
        continue
    pos, neg = [], []
    for digest, path in seen.items():
        im = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        if im is None: continue
        s = round(roi_score(tpl, im, rect), 4)
        nm = path.name
        if nm in assign_frames: pos.append((s, nm))
        else: neg.append((s, nm))
    pos.sort(); neg.sort(reverse=True)
    pmin = pos[0][0] if pos else None; nmax = neg[0][0] if neg else None
    out[name] = {'rect': list(rect), 'tpl_std': round(float(tpl.std()),2),
                 'pos_min': pmin, 'pos_max': pos[-1][0] if pos else None, 'neg_max': nmax,
                 'margin': round(pmin-nmax,4) if (pos and neg) else None,
                 'neg_top5': [(n[1], n[0]) for n in neg[:5]]}
    print(name, 'tpl_std', round(float(tpl.std()),2), '| pos', pmin, '-', pos[-1][0], '| neg_max', nmax, '| margin', round(pmin-nmax,4))
    print('     neg top5:', [(n[1], n[0]) for n in neg[:5]])
json.dump(out, open('data/reports/round31/_probe_assign_anchor_scores.json','w',encoding='utf-8'), ensure_ascii=False, indent=1)