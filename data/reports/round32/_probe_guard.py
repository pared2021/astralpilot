import json, sys
from pathlib import Path
ROOT = Path('.').resolve()
sys.path.insert(0, str(ROOT))
import cv2
from astralpilot.core.types import Frame, Perception
from astralpilot.perception.ocr import OcrConfig, OcrEngine
from astralpilot.tasks.common import find_control, close_overlay, detect_confirm_dialog
from astralpilot.tasks.base import TaskContext

ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
base = ROOT/'data/reports/objective_rounds/objective_011_final_handoff/live_session'

def run(fname, label):
    im = cv2.imread(str(base/fname))
    frame = Frame(image=im, seq=1)
    hits = ocr.recognize(frame, None, force=True)
    perc = Perception(frame=frame, texts=hits)
    cd = detect_confirm_dialog(perc)
    print(f'== {label} ({fname})')
    print('   文本:', [h.text for h in hits])
    print('   判定为二次确认框:', cd is not None)
    ctx = TaskContext(task_id='probe', screen_id='mail')
    ctx.perception = perc
    d = close_overlay(ctx)
    if d:
        pt = (d.action.x, d.action.y)
        hit_text = None
        for h in hits:
            if h.rect.contains(*pt):
                hit_text = h.text
        print('   close_overlay ->', pt, '落在文本:', repr(hit_text), '|', d.reason)
    else:
        print('   close_overlay -> None（拒绝动作）')
    print('   拒绝计数:', ctx.ambiguity_refusals, '|', ctx.ambiguity_last_reason[:70])
    return hit_text

t1 = run('m2_01_confirm.png', '删除邮件二次确认框（危险）')
print()
t2 = run('m2_00_mail.png', '邮件列表页（普通画面，负对照）')
print()
print('=== 结论 ===')
print('  确认框上点的文本 :', repr(t1), '->', '安全（取消）' if t1 == '取消' else '危险！')
print('  普通画面上的行为  :', repr(t2), '->', '仍可点确认（正常结算不被一刀切）' if t2 in ('确认', None) else '异常')