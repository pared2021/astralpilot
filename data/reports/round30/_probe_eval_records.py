import json
from pathlib import Path
d = json.loads(Path('data/reports/round29/eval_weak_206_after_esc.json').read_text(encoding='utf-8'))
for f in d['frames']:
    if Path(f['path']).name in ('se_02.png','se_03.png','so_tmp.png'):
        print(json.dumps(f, ensure_ascii=False, indent=1)[:2500])
        print('---')