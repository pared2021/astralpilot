import json, time
from pathlib import Path
ROOT = Path(r'D:/xiix')
new = json.loads((ROOT/'data/reports/round34/eval_weak_206_after_reject_nn_only.json').read_text(encoding='utf-8'))
old = json.loads((ROOT/'data/reports/round32/eval_weak_206_after_confirm.json').read_text(encoding='utf-8'))
def stats(d, key):
    vals = [f.get(key) for f in d['frames'] if isinstance(f.get(key), (int,float))]
    vals.sort()
    n = len(vals)
    return {
      'n': n,
      'p50': round(vals[n//2], 2) if n else None,
      'p90': round(vals[int(n*0.9)], 2) if n else None,
      'max': round(vals[-1], 2) if n else None,
      'mean': round(sum(vals)/n, 2) if n else None,
    }
for key in ('wall_ms','elapsed_ms'):
    print(key, 'OLD', stats(old, key))
    print(key, 'NEW', stats(new, key))
print()
print('summary mean_wall_ms OLD', old['summary'].get('mean_wall_ms'), 'NEW', new['summary'].get('mean_wall_ms'))
