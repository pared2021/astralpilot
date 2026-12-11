import re
from pathlib import Path
s = Path('scripts/audit_objective_completion.py').read_text(encoding='utf-8').splitlines()
idx = [i for i, l in enumerate(s) if 'PROCESS_CHECK_IDS' in l or 'round_audit' in l.lower()]
print('mentions at', idx[:20])
for i in idx[:6]:
    lo = max(0, i-6)
    print()
    print(chr(10).join('%d: %s' % (k+1, s[k]) for k in range(lo, min(len(s), i+12))))
