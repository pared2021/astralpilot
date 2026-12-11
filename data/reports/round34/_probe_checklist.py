import json
from pathlib import Path

d = json.loads(Path('data/reports/objective_completion_audit/report.json').read_text(encoding='utf-8'))
cl = d.get('checklist')
print('checklist type:', type(cl).__name__)
if isinstance(cl, list):
    for c in cl:
        if isinstance(c, dict):
            print('-', c.get('id') or c.get('name'), '|', c.get('status'), '|',
                  str(c.get('detail') or c.get('note') or '')[:150])
        else:
            print('-', str(c)[:180])
elif isinstance(cl, dict):
    for k, v in cl.items():
        print('-', k, '|', str(v)[:200])
