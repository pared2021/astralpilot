import re
from pathlib import Path
s = Path('scripts/audit_objective_rounds.py').read_text(encoding='utf-8').splitlines()
idx = [i for i, l in enumerate(s) if l.startswith('def _validate_round') or l.startswith('def _validate_artifact')]
print('functions at', idx)
for i in idx:
    j = i + 1
    while j < len(s) and not (s[j].startswith('def ') or s[j].startswith('class ')):
        j += 1
    print()
    print(chr(10).join('%d: %s' % (k + 1, s[k]) for k in range(i, min(j, i + 90))))
