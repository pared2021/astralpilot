import json, sys
from pathlib import Path
ROOT = Path('.').resolve()
sys.path.insert(0, str(ROOT))
import cv2
from astralpilot.core.types import Frame, Perception
from astralpilot.cognition.screens import ScreenGraph
from astralpilot.cognition.state import StateEstimator
from astralpilot.cognition.planner import Planner
from astralpilot.core.config import ASSETS_DIR
from astralpilot.perception.assets import AssetStore
from astralpilot.perception.ocr import OcrConfig, OcrEngine

graph = ScreenGraph.from_yaml([ASSETS_DIR/'screens'/'screens.yaml'])
est = StateEstimator(graph)
store = AssetStore(ROOT/'assets'/'templates')
pl = Planner(graph, store)
ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))

p = ROOT/'data/reports/objective_rounds/objective_011_final_handoff/live_session/m2_01_confirm.png'
im = cv2.imread(str(p))
frame = Frame(image=im, seq=1)
hits = ocr.recognize(frame, None, force=True)
perc = Perception(frame=frame, texts=hits)
out = est.estimate(perc)
print('overlays:', out.sources.get('overlays'))
d = pl._detect_overlay(perc, out)
print()
if d is None:
    print('planner 没有给出关闭动作')
else:
    print('planner 关闭动作:')
    print('   action :', d.action.kind, (d.action.x, d.action.y))
    print('   reason:', d.reason)
    under = [h.text for h in hits if h.rect.contains(d.action.x, d.action.y)]
    print('   落在文本:', under or '（空白 —— 盲点）')
