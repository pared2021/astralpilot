import re, sys
from pathlib import Path
ROOT = Path('.').resolve()
sys.path.insert(0, str(ROOT))
import cv2
from astralpilot.core.types import Frame, Perception
from astralpilot.perception.ocr import OcrConfig, OcrEngine

ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
p = ROOT/'data/reports/objective_rounds/objective_011_final_handoff/live_session/m2_01_confirm.png'
im = cv2.imread(str(p))
frame = Frame(image=im, seq=1)
hits = ocr.recognize(frame, None, force=True)
perc = Perception(frame=frame, texts=hits)

print('=== 任务层的固定坐标空白点击，会不会落在确认框的「确认」上？ ===')
FIXED = [('advance_dialog 兜底', 960, 760),
         ('mainstory 点击空白继续', 960, 600),
         ('mainstory 战斗胜利继续', 960, 600),
         ('skip_cutscene 右上角', 1795, 135)]
for name, x, y in FIXED:
    under = [h.text for h in perc.texts if h.rect.contains(x, y)]
    print(f'  {name:22} ({x},{y}) -> 落在文本 {under or "（无文本，空白）"}')

print()
print('=== 结论：当前这一帧里 advance_dialog 恰好点了「取消」（x 排序在前），')
print('    但那是**布局巧合**，不是保证 —— 换个布局/换个按钮顺序就会点到「确认」。')
print()
print('=== 确认框里「确认」按钮的真实位置 ===')
for h in perc.texts:
    if h.text in ('确认', '取消'):
        print('   ', repr(h.text), h.rect.as_tuple(), 'center', h.rect.center)
