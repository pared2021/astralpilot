import json
from pathlib import Path
d = json.loads(Path('data/reports/round30/_probe_weak_fast_path_r30.json').read_text(encoding='utf-8'))
print('keys:', list(d))
for k in d:
    v = d[k]
    if isinstance(v, dict) and len(json.dumps(v)) < 1200:
        print(k, '=', json.dumps(v, ensure_ascii=False)[:900])
    elif not isinstance(v, (dict, list)):
        print(k, '=', v)
    else:
        print(k, ': dict/list len', len(v))