import json, re, sys
from pathlib import Path
ROOT = Path('.').resolve()
sys.path.insert(0, str(ROOT))
import cv2
from astralpilot.core.types import Frame, Rect
from astralpilot.perception.ocr import OcrConfig, OcrEngine

ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
norm = lambda t: re.sub(r'\s+', '', t)

PROBES = ['星穹铁道', '开始游戏', '登录', '更新内容', '乐园漫记', '差分宇宙', '月下奇谭',
          '黑塔的商店', '概率艺术馆', '灵感回路', '运行记录', '攻略大全', '可能性画廊']

def probe(path):
    im = cv2.imread(str(path))
    if im is None:
        return None
    hits = ocr.recognize(Frame(image=im, seq=1), None, force=True)
    texts = {norm(h.text): (h.rect.as_tuple(), round(h.score, 3)) for h in hits}
    return texts

print('=== 标准登录页（real_frames/login_live_20261129）===')
std = []
for p in sorted(Path('data/real_frames/login_live_20261129').glob('*.png')):
    t = probe(p)
    if t is None:
        continue
    std.append(t)
    print(' ', p.name, '| 命中探针:', [x for x in PROBES if x in t])

print()
print('=== 活动登录页（frame_34_after_elevated_f.png）===')
act = probe(ROOT/'data/reports/objective_rounds/objective_011_final_handoff/live_session/frame_34_after_elevated_f.png')
print('  命中探针:', [x for x in PROBES if x in act])
print('  全部文本:', sorted(act)[:24])

print()
common = set()
if std:
    inter = set(std[0])
    for t in std[1:]:
        inter &= set(t)
    common = inter
print('标准登录帧**全部**都有的文本:', sorted(common))
print()
print('活动页与标准页共有:', sorted(set(act) & common))
