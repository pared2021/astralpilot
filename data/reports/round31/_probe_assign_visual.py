import cv2
from pathlib import Path
import numpy as np
base = Path(r'data/reports/objective_rounds/objective_011_final_handoff/live_session')
out = Path('data/reports/round31')
rect = (1300, 480, 260, 140)
names = ['dp_02_assign','frame_45_map_tab2','frame_46_map_tab3','frame_47_map_zoom']
rows = []
for n in names:
    im = cv2.imread(str(base/(n+'.png')))
    crop = im[rect[1]:rect[1]+rect[3], rect[0]:rect[0]+rect[2]]
    crop = cv2.resize(crop, (rect[2]*2, rect[3]*2), interpolation=cv2.INTER_NEAREST)
    cv2.putText(crop, n, (4, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0,0,255), 2)
    rows.append(crop)
grid = np.vstack([np.hstack(rows[0:2]), np.hstack(rows[2:4])])
cv2.imwrite(str(out/'assign_right_panel.png'), grid)
print('grid', grid.shape)