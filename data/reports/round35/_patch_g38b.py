#!/usr/bin/env python3
from pathlib import Path

ROOT = Path(r"D:\xiix")
path = ROOT / "astralpilot/cognition/state.py"
old = (
    "        if known and conf < self.cfg.min_known_confidence and not strong:\r\n"
    "            return ScreenEstimate(\r\n"
    "                UNKNOWN, round(min(1.0, max(0.0, conf)), 4), known=False,\r\n"
    "                candidates=candidates, labels=labels,\r\n"
    "                reason=(f\"置信不足({conf:.3f}<{self.cfg.min_known_confidence}):\"\r\n"
    "                       \"候选打平/证据弱，不判已知界面\"),\r\n"
    "            )\r\n"
).encode("utf-8")
new = (
    "        if known and conf < self.cfg.min_known_confidence and not strong:\r\n"
    "            message = (f\"置信不足({conf:.3f}<{self.cfg.min_known_confidence}):\"\r\n"
    "                       \"候选打平/证据弱，不判已知界面\")\r\n"
    "            # estimate() 收尾会用 best.evidence 覆盖 est.reason，所以说明必须\r\n"
    "            # 写进 evidence；插到最前面，保证不会被 [:6] 截掉。\r\n"
    "            best.evidence.insert(0, message)\r\n"
    "            return ScreenEstimate(\r\n"
    "                UNKNOWN, round(min(1.0, max(0.0, conf)), 4), known=False,\r\n"
    "                candidates=candidates, labels=labels, reason=message,\r\n"
    "            )\r\n"
).encode("utf-8")
data = path.read_bytes()
if data.count(old) != 1:
    raise SystemExit(f"pattern count={data.count(old)}")
path.write_bytes(data.replace(old, new))
after = path.read_bytes()
print("crlf", after.count(b"\r\n"), "lf", after.count(b"\n"), "only_lf", after.count(b"\n") - after.count(b"\r\n"))
