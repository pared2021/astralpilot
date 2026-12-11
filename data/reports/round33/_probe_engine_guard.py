import sys
from pathlib import Path
ROOT = Path('.').resolve()
sys.path.insert(0, str(ROOT))
import numpy as np
from astralpilot.core.types import Action, ActionKind, Decision, Frame, OcrHit, Perception, Rect
from astralpilot.runtime.engine import Engine
from astralpilot.tasks.common import detect_confirm_dialog
from astralpilot.tasks.base import TaskContext

hits = [
    OcrHit(text='确认', rect=Rect(1159, 655, 57, 33), score=0.99),
    OcrHit(text='取消', rect=Rect(742, 655, 56, 34), score=0.99),
]
perc = Perception(frame=Frame(image=np.zeros((1080,1920,3), np.uint8), seq=1), texts=hits)

class FakeBus:
    def publish(self, *a, **k):
        pass

class FakeEngine:
    _guard_irreversible_click = Engine._guard_irreversible_click
    def __init__(self):
        self.bus = FakeBus()

eng = FakeEngine()
ctx = TaskContext(task_id='probe', screen_id='mail')
print('判为确认框:', detect_confirm_dialog(perc) is not None)

d = Decision(action=Action.click(1187, 671, reason='想点确认'),
             screen_id='mail', confidence=0.9, reason='x', source='task', task_id='probe')
out = eng._guard_irreversible_click(d, perc, ctx)
print('想点确认 ->', out.action.kind if out else None, '|', (out.reason[:90] if out else None))
print('拒绝计数:', ctx.ambiguity_refusals)

d2 = Decision(action=Action.click(770, 672, reason='点取消'),
              screen_id='mail', confidence=0.9, reason='x', source='task', task_id='probe')
out2 = eng._guard_irreversible_click(d2, perc, ctx)
print('点取消   ->', out2, '(None = 未拦截，正确) | 拒绝计数', ctx.ambiguity_refusals)

plain = Perception(frame=Frame(image=np.zeros((1080,1920,3), np.uint8), seq=1),
                   texts=[OcrHit(text='确认', rect=Rect(1159,655,57,33), score=0.99)])
d3 = Decision(action=Action.click(1187, 671, reason='普通结算确认'),
              screen_id='reward_popup', confidence=0.9, reason='x', source='task', task_id='probe')
out3 = eng._guard_irreversible_click(d3, plain, ctx)
print('普通页确认 ->', out3, '(None = 未拦截，正确) | 拒绝计数', ctx.ambiguity_refusals)
