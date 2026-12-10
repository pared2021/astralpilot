"""round17：从 281 张真实帧的 OCR 结果里，按界面关键词自动归类，并找出还没真实锚点的界面的标题候选。"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

import yaml

ROOT = Path("D:/xiix")
TITLES = json.loads((ROOT / "data/reports/round17/corpus_titles.json").read_text(encoding="utf-8"))
SCREENS = yaml.safe_load((ROOT / "assets/screens/screens.yaml").read_text(encoding="utf-8"))["screens"]
REAL_INDEX = yaml.safe_load((ROOT / "assets/templates/real/index.yaml").read_text(encoding="utf-8")) or {}
FROZEN = json.loads((ROOT / "data/reports/round04/frozen_test_set.json").read_text(encoding="utf-8"))["frames"]
EVAL_NAMES = {Path(f["path"]).name for f in FROZEN}

anchored = {}
for item in REAL_INDEX.get("templates") or []:
    anchored.setdefault(item.get("screen_id"), []).append(item.get("template_id"))


def norm(text: str) -> str:
    return re.sub(r"\s+", "", text)


def screen_keywords(screen_id: str) -> list[str]:
    node = SCREENS.get(screen_id) or {}
    out = list(node.get("keywords") or [])
    for group in node.get("ocr_semantic_groups") or []:
        out.extend(group)
    return [norm(k) for k in out if k and len(k) >= 2]


assigned = {}
for row in TITLES:
    texts = {norm(t["text"]) for t in row["texts"]}
    scores = {}
    for screen_id in SCREENS:
        keys = screen_keywords(screen_id)
        if not keys:
            continue
        hit = sum(1 for k in keys if any(k in t for t in texts))
        if hit:
            scores[screen_id] = hit
    if not scores:
        continue
    best = max(scores.values())
    winners = [s for s, v in scores.items() if v == best]
    if best >= 2 and len(winners) == 1:
        assigned[row["frame"]] = winners[0]

groups = defaultdict(list)
for frame, screen_id in assigned.items():
    groups[screen_id].append(frame)

out = {"frames_scanned": len(TITLES), "assigned_frames": len(assigned),
       "screens": {}}
for screen_id, frames in sorted(groups.items(), key=lambda kv: -len(kv[1])):
    # 该屏幕下跨帧稳定的文字
    per_text = defaultdict(list)
    for row in TITLES:
        if row["frame"] not in frames:
            continue
        for item in row["texts"]:
            per_text[norm(item["text"])].append((row["frame"], item["rect"]))
    stable = {}
    for text, hits in per_text.items():
        if len(hits) < max(2, len(frames) // 2):
            continue
        rects = [h[1] for h in hits]
        drift = max(max(abs(a - b) for a, b in zip(rects[0], r)) for r in rects)
        stable[text] = {"frames": len(hits), "rect": rects[0], "drift_px": drift}
    out["screens"][screen_id] = {
        "frames": len(frames),
        "has_real_anchor": bool(anchored.get(screen_id)),
        "real_anchors": anchored.get(screen_id, []),
        "stable_texts": dict(sorted(stable.items(), key=lambda kv: (-kv[1]["frames"], kv[1]["drift_px"]))),
        "sample_frames": frames[:3],
    }
    print("{:>18} frames={:<4} anchored={:<5} stable_texts={}".format(
        screen_id, len(frames), bool(anchored.get(screen_id)), list(stable)[:6]))

dest = ROOT / "data/reports/round17/corpus_screen_groups.json"
dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"assigned": len(assigned), "screens": len(out["screens"])}, ensure_ascii=False))
