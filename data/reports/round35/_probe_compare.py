#!/usr/bin/env python3
"""Compare two evaluate/measure outputs frame by frame (align by full path + index).

Round34 lesson: aligning by basename loses frames whose basename repeats
(frame.png appears 4 times in the 206-frame corpus), so alignment must use the
full path and report duplicate basenames explicitly.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path


def load(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("frames") or data.get("samples") or []


def main() -> int:
    before = load(Path(sys.argv[1]))
    after = load(Path(sys.argv[2]))
    key_before = [str(f.get("path") or f.get("name") or "") for f in before]
    key_after = [str(f.get("path") or f.get("name") or "") for f in after]
    dupes = {name: count for name, count in Counter(Path(k).name for k in key_after).items() if count > 1}
    print("frames before/after:", len(before), len(after))
    print("duplicate basenames in after:", dupes)
    changed = []
    for index, (b, a) in enumerate(zip(before, after)):
        kb, ka = key_before[index], key_after[index]
        if kb != ka:
            print("KEY DRIFT at", index, kb, "!=", ka)
            continue
        bs, as_ = str(b.get("screen_id")), str(a.get("screen_id"))
        bk, ak = bool(b.get("known")), bool(a.get("known"))
        bp, ap = str(b.get("primary") or b.get("screen_id")), str(a.get("primary") or a.get("screen_id"))
        if (bs, bk, bp) != (as_, ak, ap):
            changed.append({
                "index": index, "path": ka, "label": b.get("label"),
                "before": {"screen_id": bs, "known": bk, "primary": bp, "conf": b.get("confidence")},
                "after": {"screen_id": as_, "known": ak, "primary": ap, "conf": a.get("confidence")},
            })
    print("changed frames:", len(changed))
    for row in changed:
        print(" ", Path(row["path"]).name, "|", row["label"],
              "|", row["before"], "->", row["after"])
    weak_before = sum(1 for f in before if str(f.get("screen_id")) == str(f.get("label")))
    weak_after = sum(1 for f in after if str(f.get("screen_id")) == str(f.get("label")))
    print("weak-label base matches before/after:", weak_before, "/", weak_after)
    low_after = [f for f in after if bool(f.get("known")) and float(f.get("confidence") or 0) < 0.45]
    print("known & conf<0.45 after:", len(low_after))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
