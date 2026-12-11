#!/usr/bin/env python3
from pathlib import Path
ROOT = Path(r"D:\xiix")
p = ROOT / "data/reports/round35/full_regression.log"
text = p.read_bytes().decode("utf-16")
lines = text.splitlines()
print("total lines", len(lines))
for i, l in enumerate(lines):
    if "passed" in l or "skipped" in l or l.startswith("=") or "error" in l.lower():
        print(i, repr(l))
