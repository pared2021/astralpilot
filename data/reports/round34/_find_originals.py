import hashlib, subprocess, sys
from pathlib import Path
ROOT = Path('.').resolve()

TARGETS = {
    'scripts/capture_real_frame.py': '9f2095c0a863218d8027830d570c7562723ad0e14f723d67c0f4fd142ad7e034',
    'data/reports/objective_rounds/objective_034_independent_reverify/regression_gate_blocked.md': 'b639536f9e9a864b',
    'data/reports/handoff/round_summary_independent_reverify.md': 'f90cc4418a26dfeb',
}

def git_revs(path):
    out = subprocess.run(['git', 'log', '--all', '--format=%H', '--', path],
                         cwd=str(ROOT), capture_output=True, text=True, encoding='utf-8')
    return [r.strip() for r in (out.stdout or '').splitlines() if r.strip()]

for path, want in TARGETS.items():
    print('===', path)
    print('    want', want[:20])
    revs = git_revs(path)
    print('    revs touching it:', len(revs))
    found = False
    for rev in revs:
        blob = subprocess.run(['git', 'show', f'{rev}:{path}'],
                              cwd=str(ROOT), capture_output=True)
        if blob.returncode != 0:
            continue
        h = hashlib.sha256(blob.stdout).hexdigest()
        if h.startswith(want[:16]):
            print('    FOUND at', rev[:12], 'full', h[:20])
            found = True
            break
    if not found:
        print('    not found in git history')
    # current worktree
    f = ROOT/path
    if f.is_file():
        print('    current worktree hash', hashlib.sha256(f.read_bytes()).hexdigest()[:20])
    else:
        print('    not present in worktree')
    print()
