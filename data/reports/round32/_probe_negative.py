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

def texts_of(fname):
    im = cv2.imread(str(base/fname))
    frame = Frame(image=im, seq=1)
    hits = ocr.recognize(frame, None, force=True)
    return hits

# 负对照：真实语料里有没有「只有确认、没有取消」的弹窗帧？
# 「获得物品」结算弹窗在 mock 里有；真实语料里找只有确认键的帧
import re
corpus = json.loads((ROOT/'data/reports/round17/corpus_titles.json').read_text(encoding='utf-8'))
man = json.loads((ROOT/'data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
name_by_sha = {f['sha256']: Path(f['path']).name for f in man['frames']}
label_by_sha = {f['sha256']: f['label'] for f in man['frames']}
norm = lambda t: re.sub(r'\s+', '', t)
only_confirm = []
for row in corpus:
    ts = {norm(t['text']) for t in row['texts']}
    if '确认' in ts and '取消' not in ts:
        only_confirm.append((name_by_sha.get(row['sha256'], Path(row['frame']).name), label_by_sha.get(row['sha256'],'UNLABELED')))
print('真实语料里「有确认、无取消」的帧:', len(only_confirm))
for x in only_confirm[:8]: print('   ', x)
print()
print('=== 负对照：模拟「只有确认」的结算弹窗（无取消）===')
hits = texts_of('m2_00_mail.png')
fake = [h for h in hits if h.text in ('全部领取',)]
# 造一个只有确认键的帧：直接构造 Perception
from astralpilot.core.types import OcrHit, Rect
perc = Perception(frame=Frame(image=None, seq=1), texts=[OcrHit(text='确认', rect=Rect(1159,655,57,33), score=0.99)])
print('   detect_confirm_dialog:', detect_confirm_dialog(perc))
ctx = TaskContext(task_id='probe', screen_id='reward_popup')
ctx.perception = perc
pt = find_control(ctx, ['确认', '领取', '知道了'])
print('   find_control(["确认"]) ->', pt, '（必须能点到确认：负对照）')
print('   拒绝计数:', ctx.ambiguity_refusals)