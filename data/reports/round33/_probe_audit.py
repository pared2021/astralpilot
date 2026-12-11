import json
from pathlib import Path

d = json.loads(Path('data/reports/objective_completion_audit/report.json').read_text(encoding='utf-8'))
print('status  :', d.get('status'))
print('complete:', d.get('complete'))
print('summary :', json.dumps(d.get('summary'), ensure_ascii=False, indent=1)[:1500])
print()
print('=== blocking_items ===')
for b in d.get('blocking_items', [])[:12]:
    if isinstance(b, dict):
        print('  -', json.dumps(b, ensure_ascii=False)[:300])
    else:
        print('  -', str(b)[:300])
