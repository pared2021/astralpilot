#!/usr/bin/env python3
"""修正状态生成器：回归日志是 PowerShell 重定向写出的 UTF-16，计数改从 junit XML 取。"""
from pathlib import Path

ROOT = Path(r"D:\xiix")
p = ROOT / "data/reports/round35/_probe_build_state.py"
text = p.read_text(encoding="utf-8")

old = """    log = load_text("data/reports/round35/full_regression.log")
"""
new = """    log_bytes = (ROOT / "data/reports/round35/full_regression.log").read_bytes()
    log = (log_bytes.decode("utf-16") if log_bytes[:2] in (b"\\xff\\xfe", b"\\xfe\\xff")
           else log_bytes.decode("utf-8", "replace"))
"""
if text.count(old) != 1:
    raise SystemExit("load_text anchor not found")
text = text.replace(old, new)

old = """    tail = [line for line in log.strip().splitlines() if line.strip()][-1:] or [""]
    counts = re.search(r"(\\d+) passed.*?(\\d+) skipped", tail[0])
    regression = {
        "log": "data/reports/round35/full_regression.log",
        "junit": "data/reports/round35/full_regression.junit.xml",
        "last_line": tail[0].strip(),
        "passed": int(counts.group(1)) if counts else None,
        "skipped": int(counts.group(2)) if counts else None,
        "failed": 0 if (" failed" not in tail[0]) else None,
        "exit_code": 0 if ("failed" not in tail[0] and "error" not in tail[0]) else None,
    }
"""
new = """    import xml.etree.ElementTree as ET

    junit = ET.parse(ROOT / "data/reports/round35/full_regression.junit.xml").getroot()
    suite = junit if junit.tag == "testsuite" else junit[0]
    attrs = suite.attrib
    regression = {
        "log": "data/reports/round35/full_regression.log",
        "junit": "data/reports/round35/full_regression.junit.xml",
        "tests": int(attrs.get("tests", 0)),
        "failures": int(attrs.get("failures", 0)),
        "errors": int(attrs.get("errors", 0)),
        "skipped": int(attrs.get("skipped", 0)),
        "wall_seconds": round(float(attrs.get("time", 0.0)), 2),
        "log_encoding_note": "PowerShell 重定向写的是 UTF-16（带 BOM）；计数以 junit XML 为准。",
        "exit_code_evidence": "见 data/reports/objective_completion_audit/pytest.log（完成审计会重跑全量并记录退出码）",
    }
"""
if text.count(old) != 1:
    raise SystemExit("regression block anchor not found")
text = text.replace(old, new)
p.write_text(text, encoding="utf-8")
print("patched builder")
