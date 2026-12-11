import hashlib, json, re
from pathlib import Path
ROOT = Path(r"D:/xiix")
WM = re.compile(rb"\A---\r?\nAIGC:\r?\n(?:.*\r?\n)*?---\r?\n")

def all_variants(body):
    out = {}
    bases = {}
    b = body
    bases["asis"] = b
    bases["lstrip_nl"] = b.lstrip(b"\r\n")
    bases["rstrip_nl"] = b.rstrip(b"\r\n")
    bases["strip_nl"] = b.strip(b"\r\n")
    for bn, bv in bases.items():
        lf = bv.replace(b"\r\n", b"\n")
        for en, ev in (("lf", lf), ("crlf", lf.replace(b"\n", b"\r\n"))):
            out[bn + "|" + en] = ev
            out[bn + "|" + en + "|bom"] = b"\xef\xbb\xbf" + ev
    return out

targets = {
 "f90cc4418a26dfeb0c1c8115290588bc175120377ea931c43101629a75f325e1": "objective_034 report",
 "b639536f9e9a864b3ed3da48354dd3029f4cadbaa5e488747ec43a20efaad5d3": "objective_034 log",
}
files = {
 "data/reports/handoff/round_summary_independent_reverify.md": "f90cc4418a26dfeb0c1c8115290588bc175120377ea931c43101629a75f325e1",
 "data/reports/objective_rounds/objective_034_independent_reverify/regression_gate_blocked.md": "b639536f9e9a864b3ed3da48354dd3029f4cadbaa5e488747ec43a20efaad5d3",
}
for rel, want in files.items():
    raw = (ROOT/rel).read_bytes()
    m = WM.match(raw)
    body = raw[m.end():]
    print("==", rel, "target", want[:16])
    hitname = None
    for name, data in all_variants(body).items():
        h = hashlib.sha256(data).hexdigest()
        if h == want:
            hitname = name
            print("   MATCH variant:", name)
    if not hitname:
        print("   NO MATCH over", len(all_variants(body)), "variants")

# find the 4th unmatched registered hash
ledger = [json.loads(l) for l in (ROOT/"data/reports/objective_rounds.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
reg = {}
for rec in ledger:
    if rec.get("record_type") != "round": continue
    for art in rec.get("artifacts", []):
        reg.setdefault(art.get("sha256"), []).append((rec["round_id"], art.get("path"), art.get("role")))
    if rec.get("report_sha256"):
        reg.setdefault(rec["report_sha256"], []).append((rec["round_id"], rec.get("report_path"), "report"))
found = set()
for p in ROOT.rglob("*"):
    if not p.is_file() or ".git" in p.parts or "__pycache__" in p.parts: continue
    try: b = p.read_bytes()
    except Exception: continue
    lf = b.replace(b"\r\n", b"\n")
    for d in (b, lf, lf.replace(b"\n", b"\r\n")):
        found.add(hashlib.sha256(d).hexdigest())
unmatched = {h: v for h, v in reg.items() if h not in found}
print("UNMATCHED registered hashes:", len(unmatched))
for h, v in unmatched.items():
    print("  ", h[:16], v)
