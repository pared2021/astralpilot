import cv2, hashlib, json, sys
from pathlib import Path
import numpy as np
ROOT = Path('.').resolve()
man = json.loads((ROOT/'data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
travel = [f['path'] for f in man['frames'] if f['label']=='travel_stories']
print('travel frames', len(travel))
imgs = []
for p in travel:
    im = cv2.imread(p, cv2.IMREAD_GRAYSCALE)
    if im is not None: imgs.append(im)
stack = np.stack(imgs).astype(np.float32)
print('stack', stack.shape)
mean = stack.mean(axis=0)
std = stack.std(axis=0)
np.save('data/reports/round30/_travel_std.npy', std.astype(np.float32))
cv2.imwrite('data/reports/round30/_travel_std.png', np.clip(std*4,0,255).astype(np.uint8))
cv2.imwrite('data/reports/round30/_travel_mean.png', mean.astype(np.uint8))
print('std stats', float(std.mean()), float(std.min()), float(std.max()))
low = (std < 8).astype(np.uint8)
print('pixels with std<8:', int(low.sum()))
ys, xs = np.where(std < 8)
if len(xs):
    print('bbox of low-std pixels', int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max()))