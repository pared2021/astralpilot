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
node = graph.get('confirm_dialog')
print('confirm_dialog node:', node is not None)
print('  ocr_regions:', [r.as_tuple() for r in node.ocr_regions])
print('  scoped groups:', node.ocr_scoped_groups)
print('  overlay:', node.overlay)

base = ROOT/'data/reports/objective_rounds/objective_011_final_handoff/live_session'
for fname in ['m2_01_confirm.png', 'm2_00_mail.png', 'm2_02_after_cancel.png']:
    im = cv2.imread(str(base/fname))
    frame = Frame(image=im, seq=1)
    hits = ocr.recognize(frame, None, force=True)
    perc = Perception(frame=frame, texts=hits)
    out = est.estimate(perc)
    print(f'  {fname:24} -> primary={out.screen_id:16} labels={ {k: round(v,3) for k,v in out.labels.items()} }')
    print(f'      reason: {out.reason[:80]}')