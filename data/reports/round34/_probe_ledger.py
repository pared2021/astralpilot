import json
from pathlib import Path

p = Path('data/reports/objective_rounds.jsonl')
lines = p.read_text(encoding='utf-8').splitlines()
print('ledger lines:', len(lines))
recs = [json.loads(l) for l in lines if l.strip()]
print('=== 最后 2 条记录 ===')
for r in recs[-2:]:
    print(json.dumps(r, ensure_ascii=False, indent=1)[:2500])
    print('---')
