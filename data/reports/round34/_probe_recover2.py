import hashlib, json, subprocess, re
from pathlib import Path
ROOT = Path(r"D:/xiix")

TARGETS = {
 "f90cc4418a26dfeb0c1c8115290588bc175120377ea931c43101629a75f325e1": "report:data/reports/handoff/round_summary_independent_reverify.md",
 "b639536f9e9a864b3ed3da48354dd3029f4cadbaa5e488747ec43a20efaad5d3": "log:data/reports/objective_rounds/objective_034_independent_reverify/regression_gate_blocked.md",
 "9f2095c0a863218d8027830d570c7562723ad0e14f723d67c0f4fd142ad7e034": "code:scripts/capture_real_frame.py",
}

def run(*a):
    return subprocess.run(a, cwd=str(ROOT), capture_output=True)

def variants(b):
    out = {}
    out["raw"] = b
    try:
        t = b.decode("utf-8")
    except UnicodeDecodeError:
        return out
    lf = t.replace("\r\n", "\n")
    out["lf"] = lf.encode("utf-8")
    out["crlf"] = lf.replace("\n", "\r\n").encode("utf-8")
    out["lf_bom"] = b"\xef\xbb\xbf" + out["lf"]
    out["crlf_bom"] = b"\xef\xbb\xbf" + out["crlf"]
    # strip AIGC watermark header block
    lines = t.split("\n")
    for k in (9, 10, 11, 12):
        if len(lines) > k:
            body = "\n".join(lines[k:])
            out["strip%d_lf" % k] = body.encode("utf-8")
            out["strip%d_crlf" % k] = body.replace("\n", "\r\n").encode("utf-8")
    return out

hits = []
def check(b, label):
    for name, data in variants(b).items():
        h = hashlib.sha256(data).hexdigest()
        if h in TARGETS:
            hits.append({"target": TARGETS[h], "variant": name, "label": label, "sha256": h})

# 1) current working tree files
for rel in ["data/reports/handoff/round_summary_independent_reverify.md",
            "data/reports/objective_rounds/objective_034_independent_reverify/regression_gate_blocked.md",
            "scripts/capture_real_frame.py"]:
    p = ROOT / rel
    if p.is_file():
        check(p.read_bytes(), "worktree:" + rel)
        print("worktree size", rel, p.stat().st_size, hashlib.sha256(p.read_bytes()).hexdigest()[:16])

# 2) full history of each target path
for rel in ["data/reports/handoff/round_summary_independent_reverify.md",
            "data/reports/objective_rounds/objective_034_independent_reverify/regression_gate_blocked.md",
            "scripts/capture_real_frame.py"]:
    r = run("git", "log", "--all", "--format=%H", "--", rel)
    commits = [x for x in r.stdout.decode("utf-8", "replace").split() if x]
    print("history", rel, len(commits))
    for c in commits:
        s = run("git", "show", c + ":" + rel)
        if s.returncode == 0:
            check(s.stdout, "commit:%s:%s" % (c[:10], rel))

# 3) global blob scan with line-ending variants
r = run("git", "cat-file", "--batch-all-objects", "--batch-check")
objs = []
for line in r.stdout.decode("utf-8", "replace").splitlines():
    parts = line.split()
    if len(parts) >= 3 and parts[1] == "blob" and int(parts[2]) < 4000000:
        objs.append((parts[0], int(parts[2])))
print("blobs", len(objs))
p = subprocess.Popen(["git", "cat-file", "--batch"], cwd=str(ROOT), stdin=subprocess.PIPE, stdout=subprocess.PIPE)
import threading
def reader():
    for sha, size in objs:
        p.stdin.write((sha + "\n").encode())
    p.stdin.close()
t = threading.Thread(target=reader); t.start()
out = p.stdout
for sha, size in objs:
    hdr = out.readline().decode("ascii", "replace").split()
    data = out.read(size)
    out.read(1)
    check(data, "blob:" + sha[:10])
t.join(); p.wait()
print("HITS", json.dumps(hits, ensure_ascii=False, indent=1))
