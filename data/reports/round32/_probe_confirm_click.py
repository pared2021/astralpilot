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
from astralpilot.tasks.common import find_control
from astralpilot.tasks.base import TaskContext

graph = ScreenGraph.from_yaml([ASSETS_DIR/'screens'/'screens.yaml'])
est = StateEstimator(graph)
ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))

base = ROOT/'data/reports/objective_rounds/objective_011_final_handoff/live_session'
im = cv2.imread(str(base/'m2_01_confirm.png'))
frame = Frame(image=im, seq=1)
hits = ocr.recognize(frame, None, force=True)
print('OCR 文本:', [(h.text, h.rect.as_tuple()) for h in hits])
perc = Perception(frame=frame, texts=hits)
out = est.estimate(perc)
print()
print('判定界面:', out.screen_id, '| reason:', out.reason)
print('overlay labels:', out.labels)

# 模拟 close_overlay 会点哪个按钮
ctx = TaskContext(task_id='probe', screen_id=out.screen_id)
ctx.perception = perc
KW = ['关闭', '确认', '确定', '领取', '继续', '知道了', '取消', 'close', 'confirm', 'ok']
pt = find_control(ctx, KW)
print()
print('close_overlay 语义定位结果:', pt)
if pt:
    for h in hits:
        if h.rect.contains(*pt):
            print('   >>> 会点到文本:', repr(h.text), h.rect.as_tuple(), '<-- 这是「确认」= 不可逆删除！' if '确认' in h.text else '')