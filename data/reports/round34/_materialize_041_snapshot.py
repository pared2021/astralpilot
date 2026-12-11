"""物化 objective_041 的不可变快照（字节从 git 精确恢复）。

为什么：账本把 **可变活文件** scripts/capture_real_frame.py 登记成不可变工件。
round11/round12 合法修改了该文件（capture-guard + corpus-provenance），
于是登记哈希 9f2095c0 与工作区当前字节不一致 -> 轮次审计报 hash mismatch。
这不是"证据被破坏"，而是"绑错了东西"：证据应当指向**不可变快照**。

本脚本：
1. 从 git commit 774383b81b4e 取出登记哈希对应的原始字节（哈希必须精确匹配）；
2. 写到 data/reports/objective_rounds/objective_041_clean_clone_verification/snapshot_final/ 下；
3. 校验落盘字节的 SHA-256 == 账本登记值。

只读 git、只写新的快照文件：不改任何既有文件、不改任何哈希。
"""
import hashlib
import subprocess
from pathlib import Path

ROOT = Path(r"D:/xiix")
REGISTERED = "9f2095c0a863218d8027830d570c7562723ad0e14f723d67c0f4fd142ad7e034"
SOURCE_REV = "774383b81b4e"
SOURCE_PATH = "scripts/capture_real_frame.py"
DEST = ROOT / "data/reports/objective_rounds/objective_041_clean_clone_verification/snapshot_final/scripts/capture_real_frame.py"

blob = subprocess.run(
    ["git", "-C", str(ROOT), "show", f"{SOURCE_REV}:{SOURCE_PATH}"],
    capture_output=True, check=True,
).stdout
digest = hashlib.sha256(blob).hexdigest()
print("recovered bytes:", len(blob), "sha256:", digest)
assert digest == REGISTERED, f"字节与登记哈希不符: {digest} != {REGISTERED}"

DEST.parent.mkdir(parents=True, exist_ok=True)
DEST.write_bytes(blob)
check = hashlib.sha256(DEST.read_bytes()).hexdigest()
print("written:", DEST.relative_to(ROOT).as_posix(), "sha256:", check)
assert check == REGISTERED
print("OK: 快照字节与账本登记哈希精确一致")
