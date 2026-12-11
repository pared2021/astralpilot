import hashlib, re, unicodedata
from pathlib import Path
ROOT = Path(r"D:/xiix")
WM = re.compile(rb"\A---\r?\nAIGC:\r?\n(?:.*\r?\n)*?---\r?\n")
targets = {
 "f90cc4418a26dfeb0c1c8115290588bc175120377ea931c43101629a75f325e1": "objective_034 report",
 "b639536f9e9a864b3ed3da48354dd3029f4cadbaa5e488747ec43a20efaad5d3": "objective_034 log",
}
files = [
 "data/reports/handoff/round_summary_independent_reverify.md",
 "data/reports/objective_rounds/objective_034_independent_reverify/regression_gate_blocked.md",
]
def eol(b, kind):
    lf = b.replace(b"\r\n", b"\n")
    return lf.replace(b"\n", b"\r\n") if kind == "crlf" else lf
def transforms(b):
    out = {}
    for tag, x in (("raw", b), ("nfc", unicodedata.normalize("NFC", b.decode("utf-8", "replace")).encode()),
                   ("nfkc", unicodedata.normalize("NFKC", b.decode("utf-8", "replace")).encode())):
        for e in ("lf", "crlf"):
            y = eol(x, e)
            out[tag + "|" + e] = y
            out[tag + "|" + e + "|nonl"] = y.rstrip(b"\r\n")
            out[tag + "|" + e + "|nl"] = y.rstrip(b"\r\n") + (b"\r\n" if e == "crlf" else b"\n")
            # 折叠 3+ 空行为 1 空行
            out[tag + "|" + e + "|collapse_blank"] = re.sub(rb"(\r?\n){3,}", b"\n\n", y)
            # 去掉所有空行
            out[tag + "|" + e + "|strip_blank"] = b"\n".join(l for l in y.split(b"\n") if l.strip())
            # 行尾空白清理
            out[tag + "|" + e + "|rstrip_lines"] = b"\n".join(l.rstrip() for l in y.split(b"\n"))
    return out
hits = []
for rel in files:
    raw = (ROOT / rel).read_bytes()
    m = WM.match(raw)
    bodies = {"with_wm": raw}
    if m:
        bodies["no_wm"] = raw[m.end():]
        bodies["no_wm_lstrip"] = raw[m.end():].lstrip(b"\r\n")
    for bn, b in bodies.items():
        for tn, data in transforms(b).items():
            h = hashlib.sha256(data).hexdigest()
            if h in targets:
                hits.append((rel, bn, tn, targets[h]))
            # 再试剥掉第二层水印（嵌套）
            m2 = WM.match(data)
            if m2:
                h2 = hashlib.sha256(data[m2.end():]).hexdigest()
                if h2 in targets:
                    hits.append((rel, bn + "+wm2", tn, targets[h2]))
print("HITS:", hits if hits else "NONE —— 原始字节不可恢复")
