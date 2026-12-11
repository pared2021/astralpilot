import json, subprocess, sys
from pathlib import Path
ROOT = Path('.').resolve()
sys.path.insert(0, str(ROOT))
r = subprocess.run([sys.executable, 'scripts/audit_objective_rounds.py'],
                   cwd=str(ROOT), capture_output=True, text=True, encoding='utf-8',
                   errors='replace', timeout=280)
print('exit', r.returncode)
print((r.stdout or '')[-1500:])
print('--- stderr tail ---')
print((r.stderr or '')[-800:])
