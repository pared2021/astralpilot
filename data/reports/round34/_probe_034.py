import hashlib, json
from pathlib import Path
ROOT = Path('.').resolve()

# objective_034 的两个文件：内容是否被改过？改动内容是什么？
p1 = ROOT/'data/reports/objective_rounds/objective_034_independent_reverify/regression_gate_blocked.md'
p2 = ROOT/'data/reports/handoff/round_summary_independent_reverify.md'
for p in (p1, p2):
    print('===', p.relative_to(ROOT), '| bytes', p.stat().st_size)
    t = p.read_text(encoding='utf-8')
    print(t[:700].replace(chr(10), ' | ')[:700])
    print()

# 账本里 objective_034 记录的内容
led = [json.loads(l) for l in (ROOT/'data/reports/objective_rounds.jsonl').read_text(encoding='utf-8').splitlines() if l.strip()]
r34 = next(r for r in led if r.get('round_id')=='objective_034_independent_reverify')
print('ledger objective_034:')
print('  result:', r34.get('result'))
print('  report_path:', r34.get('report_path'))
print('  report_sha256:', r34.get('report_sha256'))
for a in r34.get('artifacts', []):
    print('   ', a.get('role'), a.get('path'), str(a.get('sha256'))[:16])
