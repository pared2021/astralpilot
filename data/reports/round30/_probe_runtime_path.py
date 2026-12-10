import json, sys
from pathlib import Path
ROOT = Path('.').resolve()
sys.path.insert(0, str(ROOT))
import cv2
from astralpilot.core.types import Frame, Rect
from astralpilot.perception.ocr import OcrConfig, OcrEngine
from astralpilot.cognition.screens import ScreenGraph
from astralpilot.cognition.state import FusionConfig, StateEstimator
from astralpilot.core.config import ASSETS_DIR

graph = ScreenGraph.from_yaml([ASSETS_DIR/'screens'/'screens.yaml'])
est = StateEstimator(graph)
ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
node = graph.get('travel_stories')
region = node.ocr_regions[0]
print('travel_stories ocr_regions:', region.as_tuple())
print('scoped groups:', node.ocr_scoped_groups)

base = ROOT/'data/reports/objective_rounds/objective_011_final_handoff/live_session'
tests = ['se_03.png','se_05.png','so_tmp.png','event_00.png']
for name in tests:
    im = cv2.imread(str(base/name))
    frame = Frame(image=im, seq=1)
    hits = ocr.recognize(frame, [region], force=True)
    perc = type('P', (), {})()
    from astralpilot.core.types import Perception
    perc = Perception(frame=frame, texts=hits)
    out = est.estimate(perc)
    print(f'  {name:16} -> {out.screen_id:16} conf={out.confidence:.3f} reason={out.reason[:60]}')