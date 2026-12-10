import cv2, json
from pathlib import Path
import numpy as np
ROOT = Path('.').resolve()
base = ROOT/'data/reports/objective_rounds/objective_011_final_handoff/live_session'
out = ROOT/'data/reports/round31'

rect = (95, 35, 220, 65)
names = ['dp_02_assign','frame_45_map_tab2','frame_46_map_tab3','frame_47_map_zoom',
         'current_state2','d2_00','dtab_00','dt_01','m2_00']
rows = []
for n in names:
    p = base/(n+'.png')
    im = cv2.imread(str(p))
    if im is None: continue
    crop = im[rect[1]:rect[1]+rect[3], rect[0]:rect[0]+rect[2]]
    crop = cv2.resize(crop, (rect[2]*2, rect[3]*2), interpolation=cv2.INTER_NEAREST)
    cv2.putText(crop, n, (4, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0,0,255), 2)
    rows.append(crop)
cols = 3
while len(rows) % cols: rows.append(np.zeros_like(rows[0]))
grid = np.vstack([np.hstack(rows[i:i+cols]) for i in range(0, len(rows), cols)])
cv2.imwrite(str(out/'assign_title_crops.png'), grid)
print('grid', grid.shape, 'rect', rect)