import re, sys
from pathlib import Path
ROOT = Path('.').resolve()
sys.path.insert(0, str(ROOT))
import cv2
from astralpilot.core.types import Frame
from astralpilot.perception.ocr import OcrConfig, OcrEngine

ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
norm = lambda t: re.sub(r'\s+', '', t)

print('=== 真实奖励弹窗帧：有没有「确认」和「取消」并存 ===')
for rel in ['data/real_frames/daily_reward_live_20261130/dp_04_popup.png',
            'data/real_frames/daily_reward_live_20261130/dr_popup_100.png',
            'data/real_frames/daily_training_live_20261130/dv_03_daily_a.png',
            'data/real_frames/daily_training_live_20261130/hs_03_base.png']:
    p = ROOT/rel
    im = cv2.imread(str(p))
    if im is None:
        print(' ', rel, 'MISSING'); continue
    hits = ocr.recognize(Frame(image=im, seq=1), None, force=True)
    texts = sorted({norm(h.text) for h in hits})
    has_conf = '确认' in texts
    has_cancel = '取消' in texts
    print(f'  {Path(rel).name:26} 确认={has_conf} 取消={has_cancel}  -> 护栏会拦截? {has_conf and has_cancel}')
    print('      文本:', texts[:14])
