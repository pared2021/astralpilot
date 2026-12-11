import json
from pathlib import Path
new = json.loads(Path('data/reports/round32/eval_weak_206_after_confirm.json').read_text(encoding='utf-8'))
for f in new['frames']:
    if Path(f['path']).name == 'm2_01_confirm.png':
        print('screen_id:', f['screen_id'])
        print('reason  :', f['reason'])
        print('sources :', json.dumps(f['sources'], ensure_ascii=False))
        print('candidates:', f['candidates'][:4])
print()
old = json.loads(Path('data/reports/round31/eval_weak_206_after_assign.json').read_text(encoding='utf-8'))
for f in old['frames']:
    if Path(f['path']).name == 'm2_01_confirm.png':
        print('BEFORE sources:', json.dumps(f['sources'], ensure_ascii=False))