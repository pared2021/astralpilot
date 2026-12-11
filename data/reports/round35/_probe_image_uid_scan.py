#!/usr/bin/env python3
"""扫描**已入库**的图片里有没有账号信息（UID）。

为什么需要：账号 UID 属个人信息，规则要求「禁止提交含账号信息的截图」。
round35 推送后发现 UID 已存在于 origin/main 基线（handoff.json 等），
本探针用来回答一个具体问题：**入库的图片**里有没有 UID。

用法：python data/reports/round35/_probe_image_uid_scan.py <图片路径...>
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(r"D:\xiix")
UID_RE = re.compile(r"(UID\s*[:：]?\s*\d{6,12})", re.IGNORECASE)


def main() -> int:
    paths = [Path(p) for p in sys.argv[1:]]
    if not paths:
        result = subprocess.run(
            ["git", "-C", str(ROOT), "ls-files", "*.png", "*.jpg", "*.jpeg"],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        paths = [ROOT / line.strip() for line in result.stdout.splitlines() if line.strip()]
    import cv2
    from astralpilot.core.types import Frame
    from astralpilot.perception.ocr import OcrConfig, OcrEngine

    ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
    hits = []
    for path in paths:
        image = cv2.imread(str(path))
        if image is None:
            continue
        texts = [hit.text for hit in ocr.recognize(Frame(image=image), force=True)]
        joined = " ".join(texts)
        found = UID_RE.findall(joined)
        if found:
            hits.append({"path": str(path.relative_to(ROOT)).replace("\\", "/"),
                         "uid_hits": sorted(set(found))})
    print(json.dumps({"scanned": len(paths), "uid_hits": hits}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    import json  # noqa: E402

    raise SystemExit(main())
