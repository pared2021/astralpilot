import hashlib, json
from pathlib import Path
ROOT = Path(r"D:/xiix")
led = ROOT/"data/reports/objective_rounds.jsonl"
b = led.read_bytes()
print("current ledger sha256:", hashlib.sha256(b).hexdigest(), "bytes:", len(b))
h = json.loads((ROOT/"handoff.json").read_text(encoding="utf-8"))
found = []
def walk(o, path=""):
    if isinstance(o, dict):
        for k, v in o.items(): walk(v, path+"/"+str(k))
    elif isinstance(o, list):
        for i, v in enumerate(o): walk(v, path+f"[{i}]")
    elif isinstance(o, str) and "objective_rounds.jsonl" in o:
        found.append(path)
walk(h)
print("handoff refs to ledger:", len(found))
# find evidence entries mentioning the ledger
def find_evidence(o, out):
    if isinstance(o, dict):
        if isinstance(o.get("path"), str) and "objective_rounds.jsonl" in o["path"]:
            out.append(o)
        for v in o.values(): find_evidence(v, out)
    elif isinstance(o, list):
        for v in o: find_evidence(v, out)
ev = []
find_evidence(h, ev)
for e in ev[:3]:
    print("   recorded:", e.get("sha256"), "bytes:", e.get("bytes"), "exists:", e.get("exists"))
print("MATCHES CURRENT:", any(e.get("sha256") == hashlib.sha256(b).hexdigest() for e in ev))
