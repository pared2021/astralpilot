import json, re, collections
from pathlib import Path

corpus = json.loads(Path('data/reports/round17/corpus_titles.json').read_text(encoding='utf-8'))
man = json.loads(Path('data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
label_by_sha = {f['sha256']: f['label'] for f in man['frames']}
name_by_sha = {f['sha256']: Path(f['path']).name for f in man['frames']}
norm = lambda t: re.sub(r'\s+', '', t)

print('=== 全语料里精确文本「开始游戏」的帧与位置 ===')
hits = []
for row in corpus:
    for t in row['texts']:
        if norm(t['text']) == '开始游戏':
            hits.append((name_by_sha.get(row['sha256'], Path(row['frame']).name),
                         label_by_sha.get(row['sha256'], 'UNLABELED'),
                         t['rect'], round(t['score'], 3)))
print('命中帧数:', len(hits))
for h in hits:
    print('   ', h)

print()
print('=== 「乐园漫记」「差分宇宙」「更新内容」 ===')
for probe in ['乐园漫记', '差分宇宙', '更新内容', '月下奇谭', '黑塔的商店', '概率艺术馆', '灵感回路', '运行记录', '攻略大全']:
    fr = []
    for row in corpus:
        for t in row['texts']:
            if norm(t['text']) == probe:
                fr.append((name_by_sha.get(row['sha256'], Path(row['frame']).name),
                           label_by_sha.get(row['sha256'], 'UNLABELED'), t['rect']))
                break
    print(f'  {probe}: {len(fr)} 帧 -> {fr[:4]}')
