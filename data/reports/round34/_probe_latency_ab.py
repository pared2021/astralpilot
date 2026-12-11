"""同口径对照：把 state.py 临时切回改前版本，测同一批 16 帧的延迟。

目的：区分「本轮改动导致的延迟回退」与「机器负载波动」。
只读：git stash 改前版本 -> 测 -> 立即恢复。任何异常都必须恢复。
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(r'D:/xiix')
TARGET = ROOT/'astralpilot/cognition/state.py'
BACKUP = ROOT/'data/reports/round34/_state_py_round34_backup.py'

shutil.copy2(TARGET, BACKUP)
before = TARGET.read_bytes()
try:
    old = subprocess.run(['git','-C',str(ROOT),'show','HEAD:astralpilot/cognition/state.py'],
                         capture_output=True, check=True).stdout
    TARGET.write_bytes(old)
    r = subprocess.run([sys.executable, str(ROOT/'data/reports/round34/_product_policy_latency.py')],
                       capture_output=True, text=True, cwd=str(ROOT))
    tail = [l for l in r.stdout.splitlines() if l.startswith('{')]
    print('BASELINE (HEAD state.py):', tail[-1] if tail else r.stdout[-500:])
finally:
    TARGET.write_bytes(before)
    print('restored, identical:', TARGET.read_bytes() == before)
