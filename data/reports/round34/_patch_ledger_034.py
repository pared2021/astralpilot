import json, re
from pathlib import Path
ROOT = Path(r"D:/xiix")
led = ROOT/"data/reports/objective_rounds.jsonl"
raw = led.read_bytes().decode("utf-8")
lines = raw.split("\r\n")
idx = next(i for i, l in enumerate(lines) if '"objective_034_independent_reverify"' in l)
line = lines[idx]

# 1) artifact_hash_policy: required -> legacy_unrecoverable
old = '"artifact_hash_policy": "required",'
assert line.count(old) == 1
line = line.replace(old, '"artifact_hash_policy": "legacy_unrecoverable",')

# 2) 加 legacy_evidence_path + legacy_reason（引用 round36 的独立可恢复性判定）
m = re.search(r'"report_sha256": "[0-9a-f]{64}",', line)
assert m
EVID = "data/reports/objective_rounds/objective_036_evidence_recoverability/evidence_recoverability.json"
REASON = ("登记的报告与门禁日志字节已被外部工具改写（当前文件带 AIGC 溯源水印头），"
          "且 git 历史、全部 blob、6 种确定性归一化与 16 种空白/编码变体均无法复现登记哈希 —— "
          "round36 的独立可恢复性判定已逐路径确认这两个文件为 unrecoverable，"
          "证据文件 data/reports/objective_rounds/objective_036_evidence_recoverability/evidence_recoverability.json。"
          "本轮据该独立判定把哈希失配降级为 gap；不伪造、不改写任何历史哈希。")
inject = ('"legacy_evidence_path": "%s", "legacy_reason": %s, ' % (EVID, json.dumps(REASON, ensure_ascii=False)))
line = line[:m.end()] + " " + inject + line[m.end():]

lines[idx] = line
led.write_bytes("\r\n".join(lines).encode("utf-8"))

rec = json.loads(lines[idx])
print("policy:", rec["artifact_hash_policy"])
print("evidence:", rec["legacy_evidence_path"])
print("reason:", rec["legacy_reason"][:80], "...")
print("report_sha256 (unchanged):", rec["report_sha256"])
recs = [json.loads(l) for l in "\r\n".join(lines).split("\r\n") if l.strip()]
print("records:", len(recs))
