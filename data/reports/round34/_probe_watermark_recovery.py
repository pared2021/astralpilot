import hashlib, json, re, subprocess
from pathlib import Path
ROOT = Path(r"D:/xiix")

WM = re.compile(rb"\A---\r?\nAIGC:\r?\n(?:.*\r?\n)*?---\r?\n", re.M)

def strip_wm(b):
    m = WM.match(b)
    if not m:
        return None
    return b[m.end():]

def variants(b):
    out = {"raw": b}
    lf = b.replace(b"\r\n", b"\n")
    out["lf"] = lf
    out["crlf"] = lf.replace(b"\n", b"\r\n")
    out["lf_nonl"] = lf.rstrip(b"\n")
    out["crlf_nonl"] = out["crlf"].rstrip(b"\r\n")
    out["lf_nl"] = lf.rstrip(b"\n") + b"\n"
    out["crlf_nl"] = out["crlf"].rstrip(b"\r\n") + b"\r\n"
    return out

def hit(b, label, results):
    for name, data in variants(b).items():
        results.setdefault(hashlib.sha256(data).hexdigest(), []).append(label + "|" + name)

# 1) scan whole repo for watermark files, test each against ledger hashes
ledger = [json.loads(l) for l in (ROOT/"data/reports/objective_rounds.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
reg = {}
for rec in ledger:
    if rec.get("record_type") != "round":
        continue
    for art in rec.get("artifacts", []):
        reg.setdefault(art.get("sha256"), []).append((rec["round_id"], art.get("path"), art.get("role")))
    if rec.get("report_sha256"):
        reg.setdefault(rec["report_sha256"], []).append((rec["round_id"], rec.get("report_path"), "report"))

print("registered hash targets:", len(reg))
results = {}
wm_files = 0
scanned = 0
for p in ROOT.rglob("*"):
    if not p.is_file():
        continue
    if ".git" in p.parts or "__pycache__" in p.parts:
        continue
    try:
        b = p.read_bytes()
    except Exception:
        continue
    scanned += 1
    s = strip_wm(b)
    if s is not None:
        wm_files += 1
        rel = p.relative_to(ROOT).as_posix()
        print("WATERMARK FILE:", rel, len(b), "->", len(s))
    hit(b, "work:" + p.relative_to(ROOT).as_posix(), results)
print("scanned files:", scanned, "watermark files:", wm_files)
matched = {h: v for h, v in results.items() if h in reg}
print("MATCHED registered hashes:", len(matched))
for h, v in matched.items():
    print("  ", h[:16], "->", reg[h][:2], "via", v[:4])
