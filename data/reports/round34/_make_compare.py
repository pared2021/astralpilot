import cv2, numpy as np
from pathlib import Path
ROOT = Path('.').resolve()
base = ROOT/'data/reports/objective_rounds/objective_011_final_handoff/live_session'
real = ROOT/'data/real_frames/login_live_20261129'

a = cv2.imread(str(base/'frame_34_after_elevated_f.png'))
b = cv2.imread(str(real/'frame_00_initial.png'))
c = cv2.imread(str(base/'frame_33_before_elevated_f.png'))

def small(im, w=640):
    h = int(im.shape[0] * w / im.shape[1])
    return cv2.resize(im, (w, h))

sa, sb, sc = small(a), small(b), small(c)
pad = np.full((sa.shape[0], 12, 3), 255, np.uint8)
grid = np.hstack([sa, pad, sb, pad, sc])
out = ROOT/'data/reports/round34'/'login_compare.png'
out.parent.mkdir(parents=True, exist_ok=True)
cv2.imwrite(str(out), grid)
print('grid', grid.shape)
print('左: frame_34_after_elevated_f (争议帧)')
print('中: 标准登录 frame_00_initial')
print('右: frame_33_before_elevated_f (前一帧)')
