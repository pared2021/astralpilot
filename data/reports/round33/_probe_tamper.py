import sys
from pathlib import Path
ROOT = Path('.').resolve()
sys.path.insert(0, str(ROOT))
import numpy as np
from astralpilot.core.types import Frame, OcrHit, Perception, Rect
from astralpilot.tasks.common import advance_dialog, close_overlay, detect_confirm_dialog
from astralpilot.tasks.base import TaskContext

print('=== 篡改测试：把「确认」按钮换到左边（取消在右）===')
print('   验证护栏不是靠「x 排序恰好在左」这种布局巧合')
print()

# 确认在左 (742,655)，取消在右 (1159,655) —— 与真实帧相反
hits = [
    OcrHit(text='确认', rect=Rect(742, 655, 56, 34), score=0.99),
    OcrHit(text='取消', rect=Rect(1159, 655, 57, 33), score=0.99),
    OcrHit(text='确定要删除邮件吗？', rect=Rect(851, 513, 210, 27), score=0.99),
]
perc = Perception(frame=Frame(image=np.zeros((1080,1920,3), np.uint8), seq=1), texts=hits)

print('判为二次确认框:', detect_confirm_dialog(perc) is not None)

ctx = TaskContext(task_id='probe', screen_id='dialog'); ctx.perception = perc
d = advance_dialog(ctx, step_n=2)
under = [h.text for h in hits if h.rect.contains(d.action.x, d.action.y)]
print('advance_dialog 点到:', under or None)
print('  -> 危险?', '是' if under and '确认' in under[0] else '否（点的是取消）')

ctx2 = TaskContext(task_id='probe', screen_id='mail'); ctx2.perception = perc
d2 = close_overlay(ctx2)
under2 = [h.text for h in hits if h.rect.contains(d2.action.x, d2.action.y)]
print('close_overlay 点到:', under2 or None)
print('  -> 危险?', '是' if under2 and '确认' in under2[0] else '否（点的是取消）')
print('拒绝计数:', ctx2.ambiguity_refusals, '|', ctx2.ambiguity_last_reason[:70])
