"""round17：列出 assets/templates/real 下**没有被 index.yaml 引用**的 PNG（每帧白匹配的垃圾条目）。"""
from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path("D:/xiix")
REAL = ROOT / "assets/templates/real"
index = yaml.safe_load((REAL / "index.yaml").read_text(encoding="utf-8")) or {}
referenced = set()
for item in index.get("templates") or []:
    path = item.get("path")
    if path:
        referenced.add(Path(path).resolve())
files = []
for png in sorted(REAL.rglob("*.png")):
    files.append({"file": str(png.relative_to(REAL)), "referenced": png.resolve() in referenced,
                  "bytes": png.stat().st_size})
extra = [f for f in files if not f["referenced"]]
out = {"total_png": len(files), "referenced": len(files) - len(extra), "unreferenced": extra}
print(json.dumps(out, ensure_ascii=False, indent=2))
