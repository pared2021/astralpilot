import json, subprocess
from pathlib import Path
ROOT = Path('.').resolve()

revs = ['16ee467bfa24', '774383b81b4e', '97b4eee29215']
for rev in revs:
    blob = subprocess.run(['git', 'show', f'{rev}:data/reports/objective_rounds.jsonl'],
                          cwd=str(ROOT), capture_output=True)
    if blob.returncode != 0:
        print(rev[:12], 'ledger MISSING')
        continue
    recs = [json.loads(l) for l in blob.stdout.decode('utf-8').splitlines() if l.strip()]
    r34 = next((r for r in recs if r.get('round_id') == 'objective_034_independent_reverify'), None)
    r41 = next((r for r in recs if r.get('round_id') == 'objective_041_clean_clone_verification'), None)
    print('=== ledger @', rev[:12], 'records', len(recs))
    for tag, r in (('034', r34), ('041', r41)):
        if r is None:
            print(f'   {tag}: not in ledger')
            continue
        print(f'   {tag}: result={r.get("result")} report_sha={str(r.get("report_sha256"))[:16]}')
        for a in r.get('artifacts', []):
            print(f'        {a.get("role"):5} {str(a.get("sha256"))[:16]}  {a.get("path")}')
    print()

# 报告文件在 16ee467 的哈希 vs 账本记录
blob = subprocess.run(['git', 'show', '16ee467bfa24:data/reports/handoff/round_summary_independent_reverify.md'],
                      cwd=str(ROOT), capture_output=True)
import hashlib
print('report @16ee467 sha:', hashlib.sha256(blob.stdout).hexdigest()[:16], '| ledger says f90cc4418a26dfeb')
print('report bytes @16ee467:', len(blob.stdout))
