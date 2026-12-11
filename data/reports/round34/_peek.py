from pathlib import Path
ROOT = Path('.').resolve()
for rel in ['data/reports/handoff/round_summary_independent_reverify.md',
            'data/reports/objective_rounds/objective_034_independent_reverify/regression_gate_blocked.md']:
    p = ROOT/rel
    lines = p.read_text(encoding='utf-8').splitlines()
    print('===', rel, '| lines', len(lines))
    for i, l in enumerate(lines[:26], 1):
        print(f'   {i:3}: {l[:110]}')
    print()
