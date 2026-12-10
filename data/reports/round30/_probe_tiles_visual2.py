import cv2, numpy as np
from pathlib import Path
base = Path(r'data/reports/objective_rounds/objective_011_final_handoff/live_session')
out = Path('data/reports/round30')
rect = (40, 880, 220, 90)
names = ['event_00','se_02','se_03','se_05','so_tmp','si_03']
rows = []
for n in names:
    im = cv2.imread(str(base/(n+'.png')))
    crop = im[rect[1]:rect[1]+rect[3], rect[0]:rect[0]+rect[2]]
    crop = cv2.resize(crop, (rect[2]*2, rect[3]*2), interpolation=cv2.INTER_NEAREST)
    cv2.putText(crop, n, (4, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0,0,255), 2)
    rows.append(crop)
grid = np.vstack([np.hstack(rows[0:3]), np.hstack(rows[3:6])])
cv2.imwrite(str(out/'travel_leftlist_tiles.png'), grid)
print('grid', grid.shape)
for n in names:
    im = cv2.imread(str(base/(n+'.png')), cv2.IMREAD_GRAYSCALE)
    t = im[rect[1]:rect[1]+rect[3], rect[0]:rect[0]+rect[2]]
    print(n, 'tile std', round(float(t.std()),2))
for rect2 in [(64,912,48,28),(180,912,48,28),(96,888,48,28),(60,900,60,40),(40,20,320,90)]:
    x,y,w,h = rect2
    im = cv2.imread(str(base/'event_00.png'), cv2.IMREAD_GRAYSCALE)
    t = im[y:y+h, x:x+w]
    print('rect', rect2, 'std', round(float(t.std()),2), 'min', round(float(t.min()),1), 'max', round(float(t.max()),1))