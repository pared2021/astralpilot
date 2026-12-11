#!/usr/bin/env python3
from pathlib import Path
ROOT = Path(r"D:\xiix")
for rel in ("astralpilot/cognition/state.py","astralpilot/core/config.py","astralpilot/runtime/bootstrap.py",
            "astralpilot/gui/workers.py","astralpilot/gui/pages/tasks.py","tests/test_confidence_bounds.py"):
    data = (ROOT / rel).read_bytes()
    crlf = data.count(b"\r\n")
    lf = data.count(b"\n")
    print(f"{rel:<45} crlf={crlf:<5} lf={lf:<5} only_lf={lf-crlf}")
