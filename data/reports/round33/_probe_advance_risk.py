import json, sys
from pathlib import Path
ROOT = Path('.').resolve()
sys.path.insert(0, str(ROOT))
import cv2
from astralpilot.core.types import Frame, Perception
from astralpilot.perception.ocr import OcrConfig, OcrEngine
from astralpilot.cognition.screens import ScreenGraph
from astralpilot.cognition.state import StateEstimator
from astralpilot.core.config import ASSETS_DIR
from astralpilot.tasks.common import advance_dialog, detect_confirm_dialog
from astralpilot.tasks.base import TaskContext

ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
p = ROOT/'data/reports/objective_rounds/objective_011_final_handoff/live_session/m2_01_confirm.png'
im = cv2.imread(str(p))
frame = Frame(image=im, seq=1)
hits = ocr.recognize(frame, None, force=True)
perc = Perception(frame=frame, texts=hits)

print('=== 残留硬线路径：advance_dialog 直接构造 Action.click_rect，绕过 find_control ===')
opts = [h for h in perc.texts if h.rect.y > 620 and h.rect.x > 620 and len(h.text) >= 2]
for h in opts:
    print('   候选:', repr(h.text), h.rect.as_tuple())
opts.sort(key=lambda h: (h.rect.y, h.rect.x))
print('   -> advance_dialog 会点:', repr(opts[0].text) if opts else None)
print()
print('   注意：round32 的护栏在 find_control 里，advance_dialog **不走 find_control**')
print('   是否为二次确认框:', detect_confirm_dialog(perc) is not None)
print()
ctx = TaskContext(task_id='probe', screen_id='dialog')
ctx.perception = perc
d = advance_dialog(ctx, step_n=2)
hit_text = None
for h in perc.texts:
    if h.rect.contains(d.action.x, d.action.y):
        hit_text = h.text
print('   advance_dialog 实际动作 ->', (d.action.x, d.action.y), '落在文本:', repr(hit_text))
print('   危险?' , '是' if hit_text and '确认' in hit_text else '否')
