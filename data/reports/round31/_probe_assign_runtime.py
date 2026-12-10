import json, sys
from pathlib import Path
ROOT = Path('.').resolve()
sys.path.insert(0, str(ROOT))
import cv2
from astralpilot.core.types import Frame, Perception, Rect
from astralpilot.perception.ocr import OcrConfig, OcrEngine
from astralpilot.cognition.screens import ScreenGraph
from astralpilot.cognition.state import StateEstimator
from astralpilot.core.config import ASSETS_DIR

graph = ScreenGraph.from_yaml([ASSETS_DIR/'screens'/'screens.yaml'])
est = StateEstimator(graph)
ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
node = graph.get('assign')
region = node.ocr_regions[0]
print('assign ocr_regions:', region.as_tuple(), '| scoped:', node.ocr_scoped_groups)

base = ROOT/'data/reports/objective_rounds/objective_011_final_handoff/live_session'
names = ['dp_02_assign.png','frame_45_map_tab2.png','frame_46_map_tab3.png','frame_47_map_zoom.png',
         'current_state2.png','d2_00.png','dtab_00.png','m2_00_mail.png']
for name in names:
    p = base/name
    im = cv2.imread(str(p))
    if im is None:
        print('  ', name, 'MISSING'); continue
    frame = Frame(image=im, seq=1)
    hits = ocr.recognize(frame, [region], force=True)
    perc = Perception(frame=frame, texts=hits)
    out = est.estimate(perc)
    print(f'  {name:24} -> {out.screen_id:16} conf={out.confidence:.3f}  {out.reason[:52]}')