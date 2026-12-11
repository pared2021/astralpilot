from pathlib import Path
s = Path('scripts/audit_objective_rounds.py').read_text(encoding='utf-8').splitlines()
print(chr(10).join('%d: %s' % (k + 1, s[k]) for k in range(199, 290)))
