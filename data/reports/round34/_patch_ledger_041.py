import json
from pathlib import Path
ROOT = Path(r"D:/xiix")
led = ROOT/"data/reports/objective_rounds.jsonl"
raw = led.read_bytes().decode("utf-8")

OLD_ART = '{"path": "scripts/capture_real_frame.py", "role": "code", "sha256": "9f2095c0a863218d8027830d570c7562723ad0e14f723d67c0f4fd142ad7e034"}'
NEW_ART = '{"path": "data/reports/objective_rounds/objective_041_clean_clone_verification/snapshot_final/scripts/capture_real_frame.py", "role": "code", "sha256": "9f2095c0a863218d8027830d570c7562723ad0e14f723d67c0f4fd142ad7e034"}'

# 该工件对象在本账本里只出现一次（objective_041 的那一条）
assert raw.count(OLD_ART) == 1, raw.count(OLD_ART)
raw2 = raw.replace(OLD_ART, NEW_ART)

# 在 objective_041 这一条记录里追加 artifact_reference_note（round06 已有同名字段先例）
NOTE = '"artifact_reference_note": "code/test 工件引用 round41 不可变快照；原哈希不变。快照字节从 git 774383b81b4e 精确恢复（SHA-256 与登记值逐位一致），避免后续对活文件 capture_real_frame.py 的合法修改造成历史失配。",'
lines = raw2.split("\r\n")
idx = next(i for i, l in enumerate(lines) if '"objective_041_clean_clone_verification"' in l)
rec = json.loads(lines[idx])
assert "artifact_reference_note" not in rec
# 插到 report_sha256 之后
needle = '"report_sha256": "5bcaee7137cc140201e08854ec6ae3ee9993b22ab05d2f4244b3ecb5bd45f1e",'
# 实际 report_sha256 值以文件为准
import re
m = re.search(r'"report_sha256": "[0-9a-f]{64}",', lines[idx])
assert m, "report_sha256 not found"
lines[idx] = lines[idx][:m.end()] + " " + NOTE + lines[idx][m.end():]
raw3 = "\r\n".join(lines)

# 写回（保持 CRLF）
led.write_bytes(raw3.encode("utf-8"))
print("ledger updated, bytes:", len(raw3.encode('utf-8')))
# 校验：所有记录仍可解析，且 objective_041 的工件哈希未变
recs = [json.loads(l) for l in raw3.split("\r\n") if l.strip()]
r41 = [r for r in recs if r.get("round_id") == "objective_041_clean_clone_verification"][0]
for a in r41["artifacts"]:
    if "capture_real_frame" in a["path"]:
        print("  ->", a["path"])
        print("     sha256:", a["sha256"])
print("records:", len(recs))
