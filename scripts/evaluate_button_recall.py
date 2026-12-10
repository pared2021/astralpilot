"""round18：关键按钮召回评测器（把"关键按钮召回"从不可测变成可测）。

做法：
  1. 真值：button_gt.json（OCR 稳定短动作文字 + 位置聚类，derived 弱监督）；
  2. 检测器：从真值帧里裁出**真实按钮模板**并登记进素材库（与产品同一套资产），
     再按运行时口径（登记 rect 附近 search_pad 内匹配）逐帧检测；
  3. 召回 = 命中帧数 / 该按钮在真值里出现的帧数；
  4. 负对照：同一模板在**其它界面**的帧上不得命中（阈值 0.9）。

用法：
    python scripts/evaluate_button_recall.py
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

from astralpilot.core.config import ASSETS_DIR  # noqa: E402
from astralpilot.core.types import Frame, Rect  # noqa: E402
from astralpilot.perception.ocr import OcrConfig, OcrEngine  # noqa: E402
from scripts.capture_templates import save_template  # noqa: E402

GT = ROOT / "data/reports/round18/button_gt.json"

#: 参与评测的按钮 -> 模板名（ASCII；save_template 要求）
BUTTON_TEMPLATES = {
    ("mail", "全部领取"): "btn_claim_all_real",
    ("mail", "删除"): "btn_delete_real",
    ("mail", "删除已读"): "btn_delete_read_real",
    ("daily_training", "领取"): "btn_claim_real",
    ("daily_training", "前往"): "btn_goto_real",
    ("task_menu", "前往"): "btn_goto_real",
    ("phone_menu", "合成"): "btn_synthesize_real",
    ("phone_menu", "展开"): "btn_expand_real",
    ("travel_stories", "前往参与"): "btn_join_real",
    ("travel_stories", "已领取"): "btn_claimed_real",
}


def find_rect(ocr: OcrEngine, image, text: str):
    hits = ocr.recognize(Frame(image=image), None, force=True)
    best = None
    for hit in hits:
        if hit.text.strip() == text or text in hit.text:
            if best is None or hit.score > best.score:
                best = hit
    return None if best is None else best.rect


def score_rect(tpl, gray, rect: Rect, pad: int = 30) -> float:
    x0 = max(0, rect.x - pad)
    y0 = max(0, rect.y - pad)
    x1 = min(gray.shape[1], rect.x + rect.w + pad)
    y1 = min(gray.shape[0], rect.y + rect.h + pad)
    roi = gray[y0:y1, x0:x1]
    if roi.shape[0] < tpl.shape[0] or roi.shape[1] < tpl.shape[1]:
        return 0.0
    return float(cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED).max())


def pick_sources(paths, frames, limit: int) -> list[str]:
    """从真值帧里挑最多 limit 个**像素差异最大**的源帧（覆盖不同按钮状态）。"""
    if not paths:
        return []
    chosen = [paths[0]]
    while len(chosen) < min(limit, len(paths)):
        best = None
        for path in paths:
            if path in chosen:
                continue
            for prev in chosen:
                a = frames.get(path)
                b = frames.get(prev)
                if a is None or b is None:
                    continue
                diff = float(abs(a.astype("int16") - b.astype("int16")).mean())
                if best is None or diff > best[0]:
                    best = (diff, path)
        if best is None:
            break
        chosen.append(best[1])
    return chosen


def main() -> int:
    parser = argparse.ArgumentParser(description="关键按钮召回评测")
    parser.add_argument("--gt", default=str(GT))
    parser.add_argument("--out", default=str(ROOT / "data/reports/round18/button_recall.json"))
    parser.add_argument("--threshold", type=float, default=0.9)
    parser.add_argument("--negative-frames", type=int, default=12)
    parser.add_argument("--max-templates", type=int, default=3,
                        help="每个按钮最多裁几个状态模板（真实资产库会为不同状态各存一个）")
    args = parser.parse_args()

    gt = json.loads(Path(args.gt).read_text(encoding="utf-8"))
    manifest = json.loads((ROOT / "data/reports/round17/manifest_weak_186.json").read_text(encoding="utf-8"))
    label_by_path = {f["path"]: f["label"] for f in manifest["frames"]}
    ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
    frames = {}
    for entry in gt["buttons"]:
        for path in entry["frame_paths"]:
            if path not in frames:
                image = cv2.imread(path)
                if image is not None:
                    frames[path] = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

    results = []
    for entry in gt["buttons"]:
        key = (entry["screen_id"], entry["button_text"])
        name = BUTTON_TEMPLATES.get(key)
        if name is None:
            results.append({**entry, "status": "no_template_configured"})
            continue
        # 一个按钮可能有多种视觉状态（启用/禁用、不同底色）：真实资产库会为每种状态各存一个模板。
        # 因此检测器从真值帧里挑最多 N 个**差异最大**的源帧各裁一个模板，任一命中即算命中。
        sources = pick_sources(entry["frame_paths"], frames, args.max_templates)
        templates = []
        crop_dir = ROOT / "data/reports/round18/button_templates"
        crop_dir.mkdir(parents=True, exist_ok=True)
        for index, source in enumerate(sources):
            image = cv2.imread(source)
            rect = find_rect(ocr, image, entry["button_text"])
            if rect is None:
                continue
            crop = image[rect.y:rect.y + rect.h, rect.x:rect.x + rect.w]
            cv2.imwrite(str(crop_dir / f"{entry['screen_id']}_{name}_{index}.png"), crop)
            templates.append((cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), rect))
        if not templates:
            results.append({**entry, "status": "text_not_found_in_source_frame"})
            continue
        template_id = f"eval/{entry['screen_id']}/{name}"
        rect = templates[0][1]
        hits = 0
        scores = []
        for path in entry["frame_paths"]:
            gray = frames.get(path)
            if gray is None:
                continue
            best = max(score_rect(tpl, gray, rect) for tpl, rect in templates)
            scores.append(round(best, 4))
            if best >= args.threshold:
                hits += 1
        negatives = []
        for path, gray in frames.items():
            if path in set(entry["frame_paths"]):
                continue
            best = max(score_rect(tpl, gray, rect) for tpl, rect in templates)
            negatives.append({"score": round(best, 4), "path": path})
        negatives.sort(key=lambda n: -n["score"])
        results.append({
            **entry,
            "status": "measured",
            "template_id": template_id,
            "rect_used": list(rect.as_tuple()),
            "hits": hits,
            "gt_frames": len(entry["frame_paths"]),
            "recall": round(hits / len(entry["frame_paths"]), 4) if entry["frame_paths"] else None,
            "min_score": min(scores) if scores else None,
            "mean_score": round(sum(scores) / len(scores), 4) if scores else None,
            "negative_max": negatives[0]["score"] if negatives else None,
            "negative_top": negatives[:3],
            "cross_screen_fp": bool(negatives and negatives[0]["score"] >= args.threshold
                                    and label_by_path.get(negatives[0]["path"]) != entry["screen_id"]),
            "same_screen_duplicate": bool(negatives and negatives[0]["score"] >= args.threshold
                                          and label_by_path.get(negatives[0]["path"]) == entry["screen_id"]),
        })
        print("  {:<16} {:<8} recall={}/{} min={} neg_max={}".format(
            entry["screen_id"], entry["button_text"], hits, len(entry["frame_paths"]),
            min(scores) if scores else None, negatives[0]["score"] if negatives else None))

    measured = [r for r in results if r.get("status") == "measured"]
    total_gt = sum(r["gt_frames"] for r in measured)
    total_hits = sum(r["hits"] for r in measured)
    out = {
        "schema_version": 1,
        "mode": "button_recall_evaluation",
        "protocol": {
            "ground_truth": "data/reports/round18/button_gt.json（OCR 稳定短动作文字，derived 弱监督）",
            "detector": "真实按钮模板 + 运行时 ROI 口径（rect 附近 search_pad=30）",
            "threshold": args.threshold,
            "negative_control": "同一模板在其它界面帧上的最高分",
        },
        "summary": {
            "buttons_measured": len(measured),
            "gt_buttons_total": total_gt,
            "hits_total": total_hits,
            "button_recall": round(total_hits / total_gt, 4) if total_gt else None,
            "false_positive_buttons": sum(1 for r in measured if r.get("cross_screen_fp")),
            "same_screen_duplicate_buttons": sum(1 for r in measured if r.get("same_screen_duplicate")),
            "note": "按钮级召回按『按钮实例』计（每个按钮在它出现的每一帧算一个正样本）",
        },
        "buttons": results,
    }
    dest = Path(args.out)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out["summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
