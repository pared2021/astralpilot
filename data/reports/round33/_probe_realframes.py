import json, re
from pathlib import Path

corpus = json.loads(Path('data/reports/round17/corpus_titles.json').read_text(encoding='utf-8'))
man = json.loads(Path('data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
label_by_sha = {f['sha256']: f['label'] for f in man['frames']}
name_by_sha = {f['sha256']: Path(f['path']).name for f in man['frames']}
norm = lambda t: re.sub(r'\s+', '', t)

# data/real_frames 里的登录帧（round13 的真实标题屏素材来源）
import glob
print('=== data/real_frames 里的帧 ===')
for p in sorted(glob.glob('data/real_frames/**/*.png', recursive=True)):
    print('  ', p)
