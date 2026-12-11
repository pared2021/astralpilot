import hashlib, subprocess
from pathlib import Path
ROOT = Path('.').resolve()

def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()

def show(path):
    print('===', path)
    out = subprocess.run(['git', 'log', '--all', '--format=%H %s', '--', path],
                         cwd=str(ROOT), capture_output=True, text=True, encoding='utf-8')
    for line in (out.stdout or '').splitlines():
        rev = line.split(' ', 1)[0]
        blob = subprocess.run(['git', 'show', f'{rev}:{path}'], cwd=str(ROOT), capture_output=True)
        h = sha_bytes(blob.stdout) if blob.returncode == 0 else 'ERR'
        print(f'   {rev[:12]} {h[:20]}  {line.split(" ",1)[1][:60]}')
    f = ROOT/path
    print('   worktree      ', sha_bytes(f.read_bytes())[:20] if f.is_file() else 'MISSING')
    st = subprocess.run(['git', 'status', '--short', '--', path], cwd=str(ROOT),
                         capture_output=True, text=True, encoding='utf-8')
    print('   git status:', repr(st.stdout.strip()) or '(clean)')
    print()

show('data/reports/objective_rounds.jsonl')
show('data/reports/handoff/round_summary_independent_reverify.md')
show('data/reports/objective_rounds/objective_034_independent_reverify/regression_gate_blocked.md')
