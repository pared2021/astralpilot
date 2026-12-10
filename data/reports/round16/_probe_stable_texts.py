"""round16 探查 2：找出三个目标界面上"跨帧稳定 + 像标题"的文字区域。"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PROBE = ROOT / "data" / "reports" / "round16" / "_probe_title_ocr.json"


def main() -> int:
    rows = json.loads(PROBE.read_text(encoding="utf-8"))
    by_label = defaultdict(list)
    for row in rows:
        by_label[row["label"]].append(row)
    out = {}
    for label, group in sorted(by_label.items()):
        texts = defaultdict(list)
        for row in group:
            for hit in row["hits"]:
                texts[hit["text"]].append((row["name"], hit["rect"], hit["score"]))
        stable = {t: v for t, v in texts.items() if len(v) == len(group)}
        out[label] = {
            "frames": [r["name"] for r in group],
            "stable_texts": {
                t: [{"frame": f, "rect": r, "score": s} for f, r, s in v]
                for t, v in sorted(stable.items())
            },
        }
        print("===", label, len(group), "frames")
        for text, hits in sorted(stable.items()):
            rects = [h[1] for h in hits]
            same = all(r == rects[0] for r in rects)
            print(f"   {text!r:<22} stable_rect={same} {rects[0]}")
    dest = ROOT / "data" / "reports" / "round16" / "_probe_stable_texts.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())