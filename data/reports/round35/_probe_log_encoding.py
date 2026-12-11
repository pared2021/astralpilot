#!/usr/bin/env python3
from pathlib import Path
ROOT = Path(r"D:\xiix")
p = ROOT / "data/reports/round35/full_regression.log"
data = p.read_bytes()
print("size", len(data), "bom", data[:2])
text = data.decode("utf-16") if data[:2] in (b"\xff\xfe", b"\xfe\xff") else data.decode("utf-8", "replace")
lines = [l for l in text.splitlines() if l.strip()]
print("---- last 5 lines ----")
for l in lines[-5:]:
    print(repr(l))
