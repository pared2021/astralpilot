import hashlib, subprocess
from pathlib import Path
ROOT = Path(r"D:/xiix")
TARGET = "9f2095c0a863218d8027830d570c7562723ad0e14f723d67c0f4fd142ad7e034"

def git_show(rev, path):
    r = subprocess.run(["git","-C",str(ROOT),"show",f"{rev}:{path}"],capture_output=True)
    return r.stdout if r.returncode == 0 else None

path = "scripts/capture_real_frame.py"
# 逐提交找与登记哈希一致的字节
r = subprocess.run(["git","-C",str(ROOT),"log","--format=%H","--all","--",path],capture_output=True)
revs = r.stdout.decode().split()
print("revisions touching", path, ":", len(revs))
for rev in revs:
    b = git_show(rev, path)
    if b is None: continue
    h = hashlib.sha256(b).hexdigest()
    mark = "  <<< MATCHES REGISTERED HASH" if h == TARGET else ""
    print("  ", rev[:12], len(b), h[:16], mark)
