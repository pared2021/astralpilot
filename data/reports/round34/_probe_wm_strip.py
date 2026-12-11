import hashlib, json, re
from pathlib import Path
ROOT = Path(r"D:/xiix")

WM = re.compile(rb"\A---\r?\nAIGC:\r?\n(?:.*\r?\n)*?---\r?\n")

targets = {
 "f90cc4418a26dfeb0c1c8115290588bc175120377ea931c43101629a75f325e1": "objective_034 report",
 "b639536f9e9a864b3ed3da48354dd3029f4cadbaa5e488747ec43a20efaad5d3": "objective_034 log",
 "9f2095c0a863218d8027830d570c7562723ad0e14f723d67c0f4fd142ad7e034": "objective_041 capture_real_frame.py",
}

files = [
 ("data/reports/handoff/round_summary_independent_reverify.md", "f90cc4418a26dfeb0c1c8115290588bc175120377ea931c43101629a75f325e1"),
 ("data/reports/objective_rounds/objective_034_independent_reverify/regression_gate_blocked.md", "b639536f9e9a864b3ed3da48354dd3029f4cadbaa5e488747ec43a20efaad5d3"),
]
for rel, want in files:
    b = (ROOT/rel).read_bytes()
    print("==", rel)
    print("   raw sha256      :", hashlib.sha256(b).hexdigest())
    m = WM.match(b)
    print("   watermark match :", bool(m))
    if not m:
        continue
    body = b[m.end():]
    cands = {
      "body_raw": body,
      "body_lf": body.replace(b"\r\n", b"\n"),
      "body_crlf": body.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"),
      "body_lf_nonl": body.replace(b"\r\n", b"\n").rstrip(b"\n"),
      "body_crlf_nonl": body.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n").rstrip(b"\r\n"),
      "body_lf_nl": body.replace(b"\r\n", b"\n").rstrip(b"\n") + b"\n",
      "body_crlf_nl": body.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n").rstrip(b"\r\n") + b"\r\n",
      "body_plus_wm_stripped_first_line": body,
    }
    for name, data in cands.items():
        h = hashlib.sha256(data).hexdigest()
        mark = "  <<< MATCH" if h == want else ""
        print("   %-32s %s%s" % (name, h, mark))
    print("   body starts with:", body[:60])
