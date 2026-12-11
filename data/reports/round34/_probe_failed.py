import json
from pathlib import Path

d = json.loads(Path('data/reports/objective_completion_audit/report.json').read_text(encoding='utf-8'))
for c in d.get('checklist', []):
    if isinstance(c, dict) and c.get('status') in ('failed', 'blocked'):
        print('===', c.get('id'))
        for k, v in c.items():
            if k in ('id', 'status'):
                continue
            print('   ', k, '=', str(v)[:400])
        print()
