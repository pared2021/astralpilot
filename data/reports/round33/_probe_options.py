import json, sys
from pathlib import Path
ROOT = Path('.').resolve()
sys.path.insert(0, str(ROOT))
import cv2
from astralpilot.core.types import Frame, Perception
from astralpilot.perception.ocr import OcrConfig, OcrEngine
from astralpilot.cognition.screens import ScreenGraph, ScreenNode
from astralpilot.cognition.state import StateEstimator
from astralpilot.core.config import ASSETS_DIR

ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))

# 用一个临时图验证：把 login 的 required_anchors 换成活动页的证据后是否成立
p = ROOT/'data/reports/objective_rounds/objective_011_final_handoff/live_session/frame_34_after_elevated_f.png'
im = cv2.imread(str(p))
frame = Frame(image=im, seq=1)
hits = ocr.recognize(frame, None, force=True)

print('=== 候选方案：给 login 加位置受限 OCR 语义组 ===')
print('活动页独有文本（全文语料各只出现在这 1 帧）：')
for probe in ['乐园漫记', '差分宇宙', '月下奇谭', '黑塔的商店', '概率艺术馆', '灵感回路', '运行记录', '攻略大全', '可能性画廊', '开始游戏']:
    print('   ', probe)

print()
print('=== 方案 A：给 login 加 required_anchors 的 real 分组（活动页文本无法做模板）===')
print('  问题：活动页的证据是文字，不是像素模板 -> 只能走 OCR 语义组')
print()
print('=== 方案 B：给 login 加 ocr_semantic_groups（整屏文本组）===')
print('  现有组：[星穹铁道,开始游戏] [星穹铁道,登录] [开始游戏,登录]')
print('  活动页有「开始游戏」，但没有「星穹铁道」也没有「登录」-> 整屏组也不成立')
print()
print('=== 方案 C：位置受限 OCR 语义组 ===')
print('  「开始游戏」按钮在活动页的 (1522,945,132,38) —— 屏幕右下角「进入游戏」位')
print('  需要给它一个区域约束，避免与别的界面的「开始游戏」混淆')
print()
# 查一下「开始游戏」在整个真实语料+mock里的位置分布
corpus = json.loads((ROOT/'data/reports/round17/corpus_titles.json').read_text(encoding='utf-8'))
man = json.loads((ROOT/'data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
name_by_sha = {f['sha256']: Path(f['path']).name for f in man['frames']}
print('=== 全语料「开始游戏」出现位置 ===')
for row in corpus:
    for t in row['texts']:
        if t['text'].replace(' ', '') == '开始游戏':
            print('   ', name_by_sha.get(row['sha256'], '?'), t['rect'])
print()
print('=== mock 里的开始游戏/开始探索 ===')
import subprocess
out = subprocess.run(['grep', '-rn', '开始游戏', 'mockgame/'], capture_output=True, text=True, encoding='utf-8')
print(out.stdout[:800] or '(none)')
