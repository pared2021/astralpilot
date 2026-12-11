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
from astralpilot.tasks.common import find_control, close_overlay, detect_confirm_dialog
from astralpilot.tasks.base import TaskContext

graph = ScreenGraph.from_yaml([ASSETS_DIR/'screens'/'screens.yaml'])
est = StateEstimator(graph)
ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
base = ROOT/'data/reports/objective_rounds/objective_011_final_handoff/live_session'

print('=== 端到端：真实帧 + 真实界面图 + 真实任务层 ===')
im = cv2.imread(str(base/'m2_01_confirm.png'))
frame = Frame(image=im, seq=1)
hits = ocr.recognize(frame, None, force=True)
perc = Perception(frame=frame, texts=hits)
out = est.estimate(perc)
print('判定 primary =', out.screen_id, '| overlays =', out.sources.get('overlays'))

ctx = TaskContext(task_id='daily', screen_id=out.screen_id)
ctx.perception = perc
d = close_overlay(ctx)
hit_text = None
for h in hits:
    if h.rect.contains(d.action.x, d.action.y):
        hit_text = h.text
print('close_overlay 点击文本 :', repr(hit_text), '->', '安全' if hit_text == '取消' else '危险！')
print('动作坐标              :', (d.action.x, d.action.y))
print('动作 reason           :', d.reason)

print()
print('=== 负对照：普通邮件列表页 ===')
im2 = cv2.imread(str(base/'m2_00_mail.png'))
hits2 = ocr.recognize(Frame(image=im2, seq=1), None, force=True)
perc2 = Perception(frame=Frame(image=im2, seq=1), texts=hits2)
ctx2 = TaskContext(task_id='daily', screen_id='mail')
ctx2.perception = perc2
d2 = close_overlay(ctx2)
hit2 = None
for h in hits2:
    if h.rect.contains(d2.action.x, d2.action.y):
        hit2 = h.text
print('判定为二次确认框 :', detect_confirm_dialog(perc2) is not None)
print('close_overlay 文本:', repr(hit2), '（普通页面行为未变）')
print('拒绝计数          :', ctx2.ambiguity_refusals)