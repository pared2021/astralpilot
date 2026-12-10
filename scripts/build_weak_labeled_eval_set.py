"""round17：用 OCR 关键词弱监督把 281 张真实帧里的 186 帧标成带标签评测集。

标签来源：画面 OCR 文本命中该界面在界面图里登记的关键词（>=2 个命中且唯一胜出）。
标签性质：**弱监督（derived）**，不是人工标注；已目视抽检 2 张（guide_page / dialog）正确。
用法：
    python scripts/build_weak_labeled_eval_set.py --out data/reports/round17/manifest_weak_186.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TITLES = ROOT / "data/reports/round17/corpus_titles.json"
SCREENS = ROOT / "assets/screens/screens.yaml"


def norm(text: str) -> str:
    return re.sub(r"\s+", "", text)


def main() -> int:
    parser = argparse.ArgumentParser(description="弱监督标注的真实帧评测集")
    parser.add_argument("--titles", default=str(TITLES))
    parser.add_argument("--out", default=str(ROOT / "data/reports/round17/manifest_weak_186.json"))
    args = parser.parse_args()

    screens = yaml.safe_load(SCREENS.read_text(encoding="utf-8"))["screens"]
    keywords = {}
    for screen_id, node in screens.items():
        keys = list(node.get("keywords") or [])
        for group in node.get("ocr_semantic_groups") or []:
            keys.extend(group)
        keywords[screen_id] = [norm(k) for k in keys if k and len(k) >= 2]

    rows = json.loads(Path(args.titles).read_text(encoding="utf-8"))
    frames = []
    for row in rows:
        texts = {norm(t["text"]) for t in row["texts"]}
        # 标题优先：画面左上角（x<500, y<130）的文字才是"界面标题"，
        # 它比正文里的同名词更可靠（例：任务列表里的"旅情事记"是任务名，标题区的才是页面）。
        title_texts = {norm(t["text"]) for t in row["texts"]
                       if t["rect"][0] < 500 and t["rect"][1] < 130}
        scores = {}
        for screen_id, keys in keywords.items():
            hit = sum(1 for k in keys if any(k in t for t in texts))
            title_hit = sum(1 for k in keys if any(k in t for t in title_texts))
            name_hit = 1 if any(norm(screens[screen_id].get("cn_name", "")) in t
                                for t in title_texts if screens[screen_id].get("cn_name")) else 0
            if hit:
                scores[screen_id] = hit + 3 * title_hit + 5 * name_hit
        if not scores:
            continue
        best = max(scores.values())
        winners = [s for s, v in scores.items() if v == best]
        if best < 2 or len(winners) != 1:
            continue
        # 界面图里 guide_page（星际和平指南）与 daily_training（每日实训）是同一页面的两个页签。
        # 画面上出现「每日实训」页签 + 每日任务行（活跃度/委托奖励）时，它就是每日实训页签，
        # 不能因为「星际和平指南」也在左上角就标成 guide_page（目视复核过：确实是每日实训页签）。
        if winners[0] == "guide_page" and any("每日实训" in t for t in texts):
            winners = ["daily_training"]
        path = ROOT / row["frame"]
        frames.append({
            "label": winners[0],
            "path": str(path),
            "sha256": row["sha256"],
            "source_kind": "window_capture",
            "width": 1920,
            "height": 1080,
            "weak_label": True,
            "label_evidence": {
                "keyword_hits": best,
                "matched_keywords": sorted(k for k in keywords[winners[0]]
                                          if any(k in t for t in texts)),
            },
        })
    out = {
        "schema_version": 1,
        "mode": "weakly_labeled_real_frames",
        "policy": {
            "label_source": "OCR 文本命中界面图关键词（>=2 命中且唯一胜出）",
            "label_nature": "derived（弱监督），非人工标注",
            "manual_spot_check": "guide_page / dialog 各 1 张已目视复核正确",
            "caveat": "与已裁模板同属一个采集会话 → 不算跨会话泛化证据",
        },
        "counts": {"total": len(rows), "labeled": len(frames)},
        "by_label": {},
        "frames": frames,
    }
    for frame in frames:
        out["by_label"][frame["label"]] = out["by_label"].get(frame["label"], 0) + 1
    dest = Path(args.out)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"labeled": len(frames), "by_label": out["by_label"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
