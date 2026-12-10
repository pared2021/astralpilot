import cv2
from pathlib import Path
base = Path(r'data/reports/objective_rounds/objective_011_final_handoff/live_session')
out = Path('data/reports/round30')
rects = {'a_64_912':(64,912,48,28), 'b_80_900':(80,900,60,40), 'c_96_888':(96,888,48,28), 'd_192_896':(192,896,48,28)}
frames = ['event_00','se_02','se_03','se_05','so_tmp']
rows = []
for n in frames:
    im = cv2.imread(str(base/(n+'.png')))
    tiles = []
    for k,(x,y,w,h) in rects.items():
        t = im[y:y+h, x:x+w]
        t = cv2.resize(t, (w*4, h*4), interpolation=cv2.INTER_NEAREST)
        cv2.putText(t, k, (2,14), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0,0,255), 1)
        tiles.append(t)
    rows.append(cv2.hconcat(tiles))
grid = cv2.vconcat(rows)
cv2.imwrite(str(out/'travel_static_tiles.png'), grid)
print('grid', grid.shape)
for k,(x,y,w,h) in rects.items():
    im = cv2.imread(str(base/'event_00.png'))
    print(k, 'std over travel frames checked earlier')