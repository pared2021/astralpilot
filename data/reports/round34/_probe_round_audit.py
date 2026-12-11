import json
from pathlib import Path

d = json.loads(Path('data/reports/objective_round_audit.json').read_text(encoding='utf-8'))
print('status:', d.get('status'), '| passed:', d.get('passed'))
print('summary:', json.dumps(d.get('summary'), ensure_ascii=False))
print()
bad = [r for r in d.get('rounds', []) if r.get('status') != 'passed']
print('non-passed rounds:', len(bad))
for r in bad:
    print()
    print('=== ', r.get('round_id'), '|', r.get('status'))
    print('   errors:', json.dumps(r.get('errors'), ensure_ascii=False)[:900])
    print('   gaps  :', json.dumps(r.get('gaps'), ensure_ascii=False)[:600])
