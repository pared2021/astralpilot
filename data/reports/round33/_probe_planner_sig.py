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

graph = ScreenGraph.from_yaml([ASSETS_DIR/'screens'/'screens.yaml'])
est = StateEstimator(graph)
print('Planner init:', Planner.__init__.__code__.co_varnames[:6])

from astralpilot.core.config import load_config
try:
    cfg = load_config()
except Exception:
    from astralpilot.core.config import AppConfig
    cfg = AppConfig()
pl = Planner(graph, cfg) if 'cfg' in Planner.__init__.__code__.co_varnames else None
print('planner built:', pl is not None)
