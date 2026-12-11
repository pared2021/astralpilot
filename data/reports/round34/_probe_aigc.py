import subprocess
from pathlib import Path
ROOT = Path('.').resolve()

# 1) 有多少被跟踪文件带 AIGC 头？
out = subprocess.run(['git', 'ls-files'], cwd=str(ROOT), capture_output=True, text=True, encoding='utf-8')
files = [f for f in out.stdout.splitlines() if f.strip()]
with_aigc = []
for f in files:
    p = ROOT/f
    try:
        if p.is_file() and p.stat().st_size < 3_000_000:
            head = p.read_bytes()[:400]
            if b'AIGC:' in head:
                with_aigc.append(f)
    except OSError:
        pass
print('被跟踪文件数:', len(files))
print('带 AIGC 头的:', len(with_aigc))
for f in with_aigc[:25]:
    print('   ', f)
