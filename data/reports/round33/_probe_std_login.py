import re, sys
from pathlib import Path
ROOT = Path('.').resolve()
sys.path.insert(0, str(ROOT))
import cv2
from astralpilot.core.types import Frame
from astralpilot.perception.ocr import OcrConfig, OcrEngine

ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
norm = lambda t: re.sub(r'\s+', '', t)

for name in ['frame_00_initial.png', 'frame_05_before_enter3.png']:
    p = ROOT/'data/real_frames/login_live_20261129'/name
    im = cv2.imread(str(p))
    hits = ocr.recognize(Frame(image=im, seq=1), None, force=True)
    print('==', name, 'shape', im.shape)
    for h in sorted(hits, key=lambda x: (x.rect.y, x.rect.x)):
        print('   ', repr(h.text), h.rect.as_tuple(), round(h.score, 3))
    print()
