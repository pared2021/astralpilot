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

graph = ScreenGraph.from_yaml([ASSETS_DIR/'screens'/'screens.yaml'])
est = StateEstimator(graph)
ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))

p = ROOT/'data/reports/objective_rounds/objective_011_final_handoff/live_session/frame_34_after_elevated_f.png'
im = cv2.imread(str(p))
frame = Frame(image=im, seq=1)
hits = ocr.recognize(frame, None, force=True)
perc = Perception(frame=frame, texts=hits)

node = graph.get('login')
print('login required_anchors:', node.required_anchors)
print('login anchors         :', list(node.anchors))
print()

# 只跑模板匹配，看哪些锚点命中
from astralpilot.perception.assets import AssetStore
store = AssetStore(ROOT/'assets'/'templates')
ids = store.template_ids()
th = store.match_many(frame, ids) if hasattr(store, 'match_many') else []
print('store.match_many available:', hasattr(store, 'match_many'))

out = est.estimate(perc)
print('判定:', out.screen_id, '| reason:', out.reason)
print()
br = est._last_breakdown
for b in br:
    if b.screen_id in ('login', 'world', 'main_menu'):
        print(f'  {b.screen_id:12} total={b.total:.4f} veto={b.veto} evidence={b.evidence}')
