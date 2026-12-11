import json, sys
from pathlib import Path
ROOT = Path('.').resolve()
sys.path.insert(0, str(ROOT))
import cv2
from astralpilot.core.types import Frame, Perception
from astralpilot.cognition.screens import ScreenGraph
from astralpilot.cognition.state import StateEstimator
from astralpilot.cognition.planner import Navigator
from astralpilot.core.config import ASSETS_DIR
from astralpilot.perception.assets import AssetStore

graph = ScreenGraph.from_yaml([ASSETS_DIR/'screens'/'screens.yaml'])
est = StateEstimator(graph)
store = AssetStore(ROOT/'assets'/'templates')
nav = Navigator(graph, store) if 'store' in Navigator.__init__.__code__.co_varnames else None
print('Navigator signature:', Navigator.__init__.__code__.co_varnames[:8])
