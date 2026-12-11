import json, sys
from pathlib import Path
ROOT = Path('.').resolve()
sys.path.insert(0, str(ROOT))
import cv2
from astralpilot.core.types import Frame, Perception
from astralpilot.perception.ocr import OcrConfig, OcrEngine
from astralpilot.cognition.screens import ScreenGraph
from astralpilot.cognition.state import StateEstimator
from astralpilot.cognition.planner import Navigator
from astralpilot.core.config import ASSETS_DIR

graph = ScreenGraph.from_yaml([ASSETS_DIR/'screens'/'screens.yaml'])
est = StateEstimator(graph)
ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
p = ROOT/'data/reports/objective_rounds/objective_011_final_handoff/live_session/m2_01_confirm.png'
im = cv2.imread(str(p))
frame = Frame(image=im, seq=1)
hits = ocr.recognize(frame, None, force=True)
perc = Perception(frame=frame, texts=hits)
out = est.estimate(perc)
print('overlays:', out.sources.get('overlays'))
print()
node = graph.get('confirm_dialog')
print('confirm_dialog edges:')
for e in node.edges:
    name = e.name
    matches = ('close' in name) or ('关闭' in name) or bool(e.tags and 'close' in e.tags)
    print(f'   {name:26} planner-close-filter命中={matches}')
print()
print('=> planner 的「关闭边」过滤条件是: name 含 close / 关闭 或 tags 含 close')
print('   我的边名叫 click_btn_cancel_real -> **不命中** -> 会退化成盲点右上角')
