import hashlib, json
from pathlib import Path
ROOT = Path('.').resolve()

ledger = [json.loads(l) for l in (ROOT/'data/reports/objective_rounds.jsonl').read_text(encoding='utf-8').splitlines() if l.strip()]
by_id = {r.get('round_id'): r for r in ledger}

def sha(p):
    f = ROOT/p
    if not f.is_file():
        return None
    return hashlib.sha256(f.read_bytes()).hexdigest()

for rid, paths in [
    ('objective_034_independent_reverify', None),
    ('objective_041_clean_clone_verification', ['scripts/capture_real_frame.py']),
]:
    r = by_id.get(rid)
    print('===', rid, '| result:', r.get('result'))
    for a in r.get('artifacts', []):
        p = a.get('path')
        cur = sha(p)
        rec = a.get('sha256')
        flag = 'MISMATCH' if cur and rec and cur != rec else ('MISSING' if cur is None else 'ok')
        print(f'   {flag:9} {p}')
        if flag == 'MISMATCH':
            print(f'        recorded {rec[:16]}  current {cur[:16]}')
    # report hash
    rp = r.get('report_path')
    if rp:
        cur = sha(rp)
        print(f'   {"MISMATCH" if cur != r.get("report_sha256") else "ok":9} report {rp}')
        if cur != r.get('report_sha256'):
            print(f'        recorded {str(r.get("report_sha256"))[:16]}  current {str(cur)[:16]}')
    print()
