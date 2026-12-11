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
from astralpilot.tasks.common import find_control, advance_dialog
from astralpilot.tasks.base import TaskContext

graph = ScreenGraph.from_yaml([ASSETS_DIR/'screens'/'screens.yaml'])
est = StateEstimator(graph)
ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
base = ROOT/'data/reports/objective_rounds/objective_011_final_handoff/live_session'
im = cv2.imread(str(base/'m2_01_confirm.png'))
frame = Frame(image=im, seq=1)
hits = ocr.recognize(frame, None, force=True)
perc = Perception(frame=frame, texts=hits)
out = est.estimate(perc)
print('判定:', out.screen_id, '|', out.reason)

ctx = TaskContext(task_id='probe', screen_id=out.screen_id)
ctx.perception = perc

print()
print('--- 若被当成 dialog 推进（advance_dialog 会点 y>620 且 x>620 的第一个文本）---')
opts = [h for h in perc.texts if h.rect.y > 620 and h.rect.x > 620 and len(h.text) >= 2]
for h in opts: print('    候选:', repr(h.text), h.rect.as_tuple())
if opts:
    opts.sort(key=lambda h: (h.rect.y, h.rect.x))
    print('    -> advance_dialog 会点:', repr(opts[0].text))