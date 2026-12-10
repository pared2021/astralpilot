import cv2
from pathlib import Path
base = Path(r'data/reports/objective_rounds/objective_011_final_handoff/live_session')
out = Path('data/reports/round30')
out.mkdir(parents=True, exist_ok=True)
rect = (40, 20, 320, 90)
tiles = []
for n in ['se_02','se_03','se_05','se_05','event_00','so_tmp']:
    im = cv2.imread(str(base/(n+'.png')))
    x,y,w,h = rect
    crop = im[y:y+h, x:x+w]
    cv2.imwrite(str(out/('crop_'+n+'.png')), crop)
    tiles.append(crop)
print([t.shape for t in tiles])
row1 = cv2.hconcat(tiles[:3])
row2 = cv2.hconcat(tiles[3:])
grid = cv2.vconcat([row1,row2])
cv2.imwrite(str(out/'travel_title_crops.png'), grid)
print('grid', grid.shape)