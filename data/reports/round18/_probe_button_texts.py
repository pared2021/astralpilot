"""round18 探查：真实语料里可作"按钮真值"的稳定文字（动作词）有哪些。"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path("D:/xiix")
TITLES = json.loads((ROOT / "data/reports/round17/corpus_titles.json").read_text(encoding="utf-8"))
MAN = json.loads((ROOT / "data/reports/round17/manifest_weak_186.json").read_text(encoding="utf-8"))
SCREENS = __import__("yaml").safe_load((ROOT / "assets/screens/screens.yaml").read_text(encoding="utf-8"))["screens"]

# 按钮动作词表（游戏内可点击控件的常见字样）
BUTTON_WORDS = ("领取", "前往", "一键领取", "全部领取", "删除", "关闭", "设置", "退出", "确定", "取消",
                "签到", "进入", "开始", "挑战", "派遣", "切换", "返回", "展开", "收起", "跳过", "点击",
                "使用", "装备", "合成", "前往", "继续")

label_by_frame = {}
for frame in MAN["frames"]:
    label_by_frame[frame["path"]] = frame["label"]

rows = []
for row in TITLES:
    path = str(ROOT / row["frame"])
    label = label_by_frame.get(path)
    if label is None:
        continue
    hits = []
    for item in row["texts"]:
        text = item["text"]
        if any(word in text for word in BUTTON_WORDS):
            hits.append({"text": text, "rect": item["rect"], "score": item["score"]})
    if hits:
        rows.append({"label": label, "frame": row["frame"], "buttons": hits})

per_label = defaultdict(lambda: defaultdict(int))
per_label_rect = defaultdict(list)
for row in rows:
    for item in row["buttons"]:
        per_label[row["label"]][item["text"]] += 1
        per_label_rect[(row["label"], item["text"])].append(tuple(item["rect"]))

print("frames with button-ish text:", len(rows))
for label in sorted(per_label):
    print("===", label)
    for text, count in sorted(per_label[label].items(), key=lambda kv: -kv[1])[:10]:
        rects = per_label_rect[(label, text)]
        drifts = [max(abs(a - b) for a, b in zip(rects[0], r)) for r in rects]
        print("   {:<14} n={:<4} rect={} drift_max={}".format(text, count, list(rects[0]), max(drifts) if drifts else 0))
