import cv2, hashlib, json, sys
from pathlib import Path
import numpy as np
ROOT = Path('.').resolve()
man = json.loads((ROOT/'data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
label_by_path = {str(Path(f['path']).resolve()).lower(): f['label'] for f in man['frames']}
travel = [f['path'] for f in man['frames'] if f['label']=='travel_stories']
imgs = []
for p in travel:
    im = cv2.imread(p, cv2.IMREAD_GRAYSCALE)
    if im is not None: imgs.append(im)
stack = np.stack(imgs).astype(np.float32)
std = stack.std(axis=0)

def tile_score_map(tile_w, tile_h, stride):
    h, w = std.shape
    ii = np.cumsum(np.cumsum(std, axis=0), axis=1)
    ii = np.pad(ii, ((1,0),(1,0)))
    ys = range(0, h - tile_h + 1, stride)
    xs = range(0, w - tile_w + 1, stride)
    out = []
    for y in ys:
        for x in xs:
            s = ii[y+tile_h, x+tile_w] - ii[y, x+tile_w] - ii[y+tile_h, x] + ii[y, x]
            out.append((float(s)/(tile_w*tile_h), x, y))
    out.sort()
    return out

cands = []
for tw, th, stride in [(60,40,10),(90,60,10),(48,28,8)]:
    m = tile_score_map(tw, th, stride)
    print('tile', tw, th, 'lowest std:', [ (round(s,2),x,y) for s,x,y in m[:6] ])
    for s,x,y in m[:40]:
        cands.append({'std': round(s,3), 'rect':[x,y,tw,th]})
json.dump(cands, open('data/reports/round30/_travel_tile_candidates.json','w',encoding='utf-8'), ensure_ascii=False, indent=1)
print('total candidates', len(cands))