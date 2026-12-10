import json, re, collections
from pathlib import Path

corpus = json.loads(Path('data/reports/round17/corpus_titles.json').read_text(encoding='utf-8'))
man = json.loads(Path('data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
label_by_sha = {f['sha256']: f['label'] for f in man['frames']}
name_by_sha = {f['sha256']: Path(f['path']).name for f in man['frames']}
norm = lambda t: re.sub(r'\s+', '', t)

REGION = (100, 40, 600, 110)   # assign 节点登记的 ocr_regions
x0, y0, w, h = REGION
x1, y1 = x0 + w, y0 + h

def in_region(rect):
    rx, ry, rw, rh = rect
    cx, cy = rx + rw // 2, ry + rh // 2
    return x0 <= cx < x1 and y0 <= cy < y1

tokens = collections.Counter()
frames_with = collections.defaultdict(list)
for row in corpus:
    sha = row['sha256']
    for t in row['texts']:
        if not in_region(t['rect']):
            continue
        key = norm(t['text'])
        tokens[key] += 1
        frames_with[key].append((name_by_sha.get(sha, Path(row['frame']).name), label_by_sha.get(sha, 'UNLABELED'), t['rect'], round(t['score'],3)))

print('=== 落在 assign 标题区内的文本 token ===')
for key, cnt in tokens.most_common(30):
    labs = collections.Counter(x[1] for x in frames_with[key])
    print(f'  {key!r:26} 出现 {cnt:3d} 次, 涉及帧标签: {dict(labs)}')

print()
print('=== 重点候选 token 的逐帧明细 ===')
for key in ['委托', '专属材料', '变更委托', '委托奖励', '进行中的委托', '每日实训', '邮件', '任务', '商城', '签到']:
    if key not in frames_with:
        print(f'  {key}: (区域外，无命中)')
        continue
    hits = frames_with[key]
    labs = collections.Counter(x[1] for x in hits)
    print(f'  {key}: {len(hits)} 帧  标签分布 {dict(labs)}')
    for hh in hits[:6]:
        print('       ', hh)