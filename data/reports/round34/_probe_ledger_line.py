import json
from pathlib import Path
ROOT = Path(r"D:/xiix")
led = ROOT/"data/reports/objective_rounds.jsonl"
raw = led.read_bytes()
print("bytes", len(raw), "CRLF", raw.count(b"\r\n"), "LF", raw.count(b"\n"))
lines = raw.decode("utf-8").split("\n")
print("lines:", len(lines), "| last empty:", lines[-1] == "")
target = None
for i, l in enumerate(lines):
    if '"objective_041_clean_clone_verification"' in l:
        target = i
        break
print("objective_041 line index:", target)
rec = json.loads(lines[target])
print("current capture_real_frame artifact:")
for a in rec["artifacts"]:
    if a["path"] == "scripts/capture_real_frame.py":
        print("   ", json.dumps(a, ensure_ascii=False))
