#!/usr/bin/env python3
"""Build a single-frame manifest (same schema as the frozen corpus) and score it."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(r"D:\xiix")
SRC = ROOT / "data/reports/round17/manifest_weak_186.json"


def main() -> int:
    target = sys.argv[1]
    out = Path(sys.argv[2])
    manifest = json.loads(SRC.read_text(encoding="utf-8"))
    picked = []
    for frame in manifest["frames"]:
        if str(frame.get("path", "")).endswith(target):
            digest = hashlib.sha256(Path(frame["path"]).read_bytes()).hexdigest()
            picked.append({
                "label": frame.get("label"),
                "path": frame.get("path"),
                "sha256": digest,
                "source_kind": frame.get("source_kind"),
                "source_path": frame.get("source_path", ""),
                "width": frame.get("width"),
                "height": frame.get("height"),
                "seq": frame.get("seq"),
            })
    if not picked:
        print("NOT FOUND", target)
        return 2
    out.write_text(json.dumps({"frames": picked}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("wrote", out, "frames:", len(picked))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
