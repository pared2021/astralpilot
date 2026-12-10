"""round18：从真实语料构建**按钮级真值**（button-level ground truth）。

口径：
  * 真值来源 = OCR 在同一界面里稳定出现的短动作文字（按位置聚类，位置漂移 <= 8px 视为同一个按钮）；
  * 标签性质 = derived（弱监督），不是人工标注；
  * 每条真值记录：界面、按钮文字、按钮像素矩形、出现该按钮的帧列表（sha256 + 路径）。

用法：
    python scripts/build_button_gt.py --out data/reports/round18/button_gt.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: 可点击控件的常见字样（短词优先；长句会被长度过滤挡掉）
BUTTON_WORDS = (
    "一键领取", "全部领取", "删除已读", "前往参与", "前往跃迁", "前往装备", "开始试用", "开始追踪",
    "领取奖励", "领取", "前往", "删除", "关闭", "设置", "退出", "确定", "取消", "签到", "进入",
    "开始", "挑战", "派遣", "切换", "返回", "展开", "收起", "跳过", "点击", "使用", "装备", "合成",
)
MAX_TEXT_LEN = 6


def norm(text: str) -> str:
    return re.sub(r"\s+", "", text)


def main() -> int:
    parser = argparse.ArgumentParser(description="构建按钮级真值")
    parser.add_argument("--titles", default=str(ROOT / "data/reports/round17/corpus_titles.json"))
    parser.add_argument("--manifest", default=str(ROOT / "data/reports/round17/manifest_weak_186.json"))
    parser.add_argument("--out", default=str(ROOT / "data/reports/round18/button_gt.json"))
    parser.add_argument("--min-frames", type=int, default=3)
    parser.add_argument("--max-drift", type=int, default=8)
    args = parser.parse_args()

    titles = json.loads(Path(args.titles).read_text(encoding="utf-8"))
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    label_by_path = {frame["path"]: frame["label"] for frame in manifest["frames"]}
    sha_by_path = {frame["path"]: frame["sha256"] for frame in manifest["frames"]}

    # (screen, text, 位置簇) -> 帧列表
    clusters = defaultdict(list)
    for row in titles:
        path = str(ROOT / row["frame"])
        label = label_by_path.get(path)
        if label is None:
            continue
        for item in row["texts"]:
            text = norm(item["text"])
            if len(text) > MAX_TEXT_LEN:
                continue
            if not any(word in text for word in BUTTON_WORDS):
                continue
            x, y, w, h = item["rect"]
            clusters[(label, text, x, y)].append({
                "path": path,
                "sha256": sha_by_path.get(path, ""),
                "rect": item["rect"],
            })

    # 把 (label,text,x,y) 归并成"同一个按钮"（位置相近）
    buttons = defaultdict(list)
    for (label, text, x, y), frames in clusters.items():
        target = None
        for key in buttons:
            if key[0] == label and key[1] == text:
                kx, ky = key[2], key[3]
                if abs(kx - x) <= args.max_drift and abs(ky - y) <= args.max_drift:
                    target = key
                    break
        if target is None:
            target = (label, text, x, y)
            buttons[target] = []
        buttons[target].extend(frames)

    entries = []
    for (label, text, x, y), frames in buttons.items():
        if len(frames) < args.min_frames:
            continue
        rects = [f["rect"] for f in frames]
        drift = max(max(abs(a - b) for a, b in zip(rects[0], r)) for r in rects)
        if drift > args.max_drift:
            continue
        entries.append({
            "screen_id": label,
            "button_text": text,
            "rect": rects[0],
            "frames": len(frames),
            "drift_px": drift,
            "frame_paths": sorted({f["path"] for f in frames}),
            "frame_sha256": sorted({f["sha256"] for f in frames if f["sha256"]}),
            "gt_source": "ocr（稳定短动作文字 + 位置聚类，漂移<=8px）",
            "label_nature": "derived（弱监督，非人工标注）",
        })
    entries.sort(key=lambda e: (-e["frames"], e["screen_id"], e["button_text"]))
    out = {
        "schema_version": 1,
        "mode": "button_ground_truth",
        "policy": {
            "source": "OCR 稳定短动作文字 + 位置聚类",
            "label_nature": "derived（弱监督）",
            "min_frames": args.min_frames,
            "max_drift_px": args.max_drift,
            "caveat": "与已裁模板同属一个采集会话 → 不是跨会话泛化证据",
        },
        "counts": {"buttons": len(entries),
                   "by_screen": {s: sum(1 for e in entries if e["screen_id"] == s)
                                 for s in sorted({e["screen_id"] for e in entries})}},
        "buttons": entries,
    }
    dest = Path(args.out)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out["counts"], ensure_ascii=False))
    for entry in entries[:14]:
        print("  {:<16} {:<8} frames={:<4} rect={}".format(
            entry["screen_id"], entry["button_text"], entry["frames"], entry["rect"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
