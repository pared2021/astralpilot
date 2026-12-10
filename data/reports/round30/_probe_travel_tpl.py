import cv2, json, hashlib, sys
from pathlib import Path
import yaml
ROOT = Path('.').resolve()
sys.path.insert(0, str(ROOT))
idx = yaml.safe_load((ROOT/'assets/templates/real/index.yaml').read_text(encoding='utf-8'))
tpl = [t for t in idx['templates'] if t['template_id']=='real/travel_stories/title_real'][0]
timg = cv2.imread(tpl['path'], cv2.IMREAD_GRAYSCALE)
print('template shape', timg.shape, 'rect', tpl['rect'])
man = json.loads((ROOT/'data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
rows=[]
for f in man['frames']:
    if f['label']!='travel_stories': continue
    im = cv2.imread(f['path'], cv2.IMREAD_GRAYSCALE)
    x,y,w,h = tpl['rect']; pad = tpl['search']
    x0=max(0,x-pad); y0=max(0,y-pad); x1=min(im.shape[1],x+w+pad); y1=min(im.shape[0],y+h+pad)
    roi = im[y0:y1, x0:x1]
    res = cv2.matchTemplate(roi, timg, cv2.TM_CCOEFF_NORMED)
    score = float(res.max())
    rows.append((score, Path(f['path']).name))
rows.sort()
for s,n in rows:
    print(round(s,4), n)