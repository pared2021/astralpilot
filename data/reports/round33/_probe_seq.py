import json, re
from pathlib import Path
ROOT = Path('.').resolve()
corpus = json.loads((ROOT/'data/reports/round17/corpus_titles.json').read_text(encoding='utf-8'))
man = json.loads((ROOT/'data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
name_by_sha = {f['sha256']: Path(f['path']).name for f in man['frames']}
label_by_sha = {f['sha256']: f['label'] for f in man['frames']}

# 找 live_session 里 frame_25..frame_45 的顺序
base = ROOT/'data/reports/objective_rounds/objective_011_final_handoff/live_session'
files = sorted(p.name for p in base.glob('frame_*.png'))
print('live_session frame_*.png 共', len(files))
idx = [i for i, n in enumerate(files) if n == 'frame_34_after_elevated_f.png'][0]
print('frame_34 位置:', idx, '/', len(files))
print()
print('=== 前后各 6 帧的弱标签 ===')
order = {name_by_sha.get(r['sha256'], ''): label_by_sha.get(r['sha256'], '?') for r in corpus}
for n in files[max(0, idx-6):idx+7]:
    print('  ', n, '->', order.get(n, '?'))
