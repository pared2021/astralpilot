import cv2, json, hashlib
from pathlib import Path
import numpy as np
ROOT = Path('.').resolve()

man = json.loads((ROOT/'data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
label_by_path = {str(Path(f['path']).resolve()).lower(): f['label'] for f in man['frames']}
assign_frames = [f['path'] for f in man['frames'] if Path(f['path']).name in {
    'dp_02_assign.png','frame_45_map_tab2.png','frame_46_map_tab3.png','frame_47_map_zoom.png'}]
print('assign frames:', [Path(p).name for p in assign_frames])

imgs = [cv2.imread(p, cv2.IMREAD_GRAYSCALE) for p in assign_frames]
stack = np.stack([i for i in imgs if i is not None]).astype(np.float32)
std = stack.std(axis=0)
np.save('data/reports/round31/_assign_std.npy', std.astype(np.float32))
print('stack', stack.shape, 'std mean', round(float(std.mean()),2))

def tile_map(tile_w, tile_h, stride):
    h, w = std.shape
    ii = np.cumsum(np.cumsum(std, axis=0), axis=1)
    ii = np.pad(ii, ((1,0),(1,0)))
    out = []
    for y in range(0, h - tile_h + 1, stride):
        for x in range(0, w - tile_w + 1, stride):
            s = ii[y+tile_h, x+tile_w] - ii[y, x+tile_w] - ii[y+tile_h, x] + ii[y, x]
            out.append((float(s)/(tile_w*tile_h), x, y))
    out.sort()
    return out

for tw, th, stride in [(60,40,10),(90,60,10),(48,28,8)]:
    m = tile_map(tw, th, stride)
    print(f'tile {tw}x{th} 低方差 top6:', [(round(s,3), x, y) for s, x, y in m[:6]])
json.dump([{'std': round(s,3), 'x': x, 'y': y} for s, x, y in tile_map(48,28,8)[:80]],
          open('data/reports/round31/_assign_tile_candidates.json','w',encoding='utf-8'), indent=1)