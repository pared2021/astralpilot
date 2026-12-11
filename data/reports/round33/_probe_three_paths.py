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
from astralpilot.tasks.common import advance_dialog, close_overlay, find_control
from astralpilot.tasks.base import TaskContext

graph = ScreenGraph.from_yaml([ASSETS_DIR/'screens'/'screens.yaml'])
est = StateEstimator(graph)
store = AssetStore(ROOT/'assets'/'templates')
pl = Planner(graph, store)
ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))

def load(fname):
    im = cv2.imread(str(ROOT/'data/reports/objective_rounds/objective_011_final_handoff/live_session'/fname))
    frame = Frame(image=im, seq=1)
    hits = ocr.recognize(frame, None, force=True)
    return hits, Perception(frame=frame, texts=hits)

def where(hits, d):
    for h in hits:
        if h.rect.contains(d.action.x, d.action.y):
            return h.text
    return None

print('=== 路径 A：close_overlay（round32 已覆盖）===')
hits, perc = load('m2_01_confirm.png')
ctx = TaskContext(task_id='probe', screen_id='mail'); ctx.perception = perc
d = close_overlay(ctx)
print('   点到:', repr(where(hits, d)), '| 拒绝计数:', ctx.ambiguity_refusals)

print()
print('=== 路径 B：advance_dialog（round33 新覆盖）===')
hits, perc = load('m2_01_confirm.png')
ctx = TaskContext(task_id='probe', screen_id='dialog'); ctx.perception = perc
d = advance_dialog(ctx, step_n=2)
print('   点到:', repr(where(hits, d)), '| 拒绝计数:', ctx.ambiguity_refusals)

print()
print('=== 路径 C：planner 关叠加层（round33 新覆盖）===')
hits, perc = load('m2_01_confirm.png')
out = est.estimate(perc)
d = pl._detect_overlay(perc, out)
print('   点到:', repr(where(hits, d)) if d else None, '| action:', (d.action.x, d.action.y) if d else None)
print('   reason:', d.reason if d else None)

print()
print('=== 负对照：普通邮件列表页（无确认框）===')
hits, perc = load('m2_00_mail.png')
ctx = TaskContext(task_id='probe', screen_id='mail'); ctx.perception = perc
d = close_overlay(ctx)
print('   close_overlay 点到:', repr(where(hits, d)), '| 拒绝计数:', ctx.ambiguity_refusals)
