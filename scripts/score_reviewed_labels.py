#!/usr/bin/env python3
"""按两套口径给真实帧评测结果打分：弱标签口径 vs 人工复核口径。

为什么需要（round35 G39）：
阈值冻结要求用户定口径，但两个口径的数字此前只散落在各轮报告正文里，无法复跑；
round30 的标签噪声审计结论（7 帧错例里 6 帧是弱标签错）也没有机器可读的载体。
本脚本把「人工复核真值」做成独立文件（**不改动评测集 manifest 的任何标签**），
并给出四个可复现的数字：

  1. 弱标签·底层口径     screen_id == 弱标签
  2. 弱标签·主界面口径   primary   == 弱标签
  3. 人工复核·底层口径   screen_id == 复核真值（底层界面）
  4. 人工复核·主界面口径 primary   == 复核真值（画面上看得见的东西）

「底层界面」与「主界面」的区别：叠加层（弹窗/断线）出现时，
ScreenEstimate.primary 是叠加层本身（此时能点的只有弹窗上的按钮），
screen_id 是被遮挡的底层界面。模糊背景的确认框那一帧，底层界面本就不可知。

用法：
    python scripts/score_reviewed_labels.py \
        --manifest data/reports/round17/manifest_weak_186.json \
        --eval data/reports/round35/eval_weak_206_after_g38.json \
        --corrections data/reports/round35/reviewed_label_corrections.json \
        --out data/reports/round35/reviewed_caliber_scores.json

退出码：0 打分完成；2 证据完整性问题（帧缺失 / 哈希失配 / 评测帧不在清单里）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _norm(path_text: str) -> str:
    try:
        return str(Path(path_text).resolve()).replace("\\", "/").lower()
    except OSError:
        return str(path_text).replace("\\", "/").lower()


def _rate(hit: int, total: int) -> float:
    return round(hit / total, 6) if total else 0.0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="按弱标签/人工复核两套口径给真实帧评测打分")
    parser.add_argument("--manifest", default="data/reports/round17/manifest_weak_186.json")
    parser.add_argument("--eval", required=True, help="evaluate_real_samples.py 的输出 JSON")
    parser.add_argument("--corrections", default="data/reports/round35/reviewed_label_corrections.json")
    parser.add_argument("--out", default=None)
    parser.add_argument("--root", default=str(ROOT))
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()

    manifest = json.loads((root / args.manifest).read_text(encoding="utf-8"))
    evaluation = json.loads((root / args.eval).read_text(encoding="utf-8"))
    corrections_doc = json.loads((root / args.corrections).read_text(encoding="utf-8"))

    weak: dict[str, dict[str, Any]] = {}
    for frame in manifest.get("frames") or []:
        weak[_norm(str(frame.get("path") or ""))] = {
            "label": str(frame.get("label") or ""),
            "sha256": str(frame.get("sha256") or ""),
        }

    corrections: dict[str, dict[str, Any]] = {}
    for entry in corrections_doc.get("frames") or []:
        corrections[_norm(str(entry.get("frame") or ""))] = entry

    integrity: list[dict[str, Any]] = []
    for key, record in weak.items():
        path = Path(key)
        if not path.is_file():
            integrity.append({"path": key, "reason": "frame_missing"})
            continue
        actual = sha256_file(path)
        if record["sha256"] and actual != record["sha256"]:
            integrity.append({
                "path": key, "reason": "sha256_mismatch",
                "expected": record["sha256"], "actual": actual,
            })

    scored: list[dict[str, Any]] = []
    missing_from_manifest: list[str] = []
    for frame in evaluation.get("frames") or []:
        key = _norm(str(frame.get("path") or ""))
        if key not in weak:
            missing_from_manifest.append(str(frame.get("path") or ""))
            continue
        correction = corrections.get(key)
        base = str((correction or {}).get("reviewed_base_label") or weak[key]["label"])
        primary = str((correction or {}).get("reviewed_primary_label") or weak[key]["label"])
        screen_id = str(frame.get("screen_id") or "unknown")
        frame_primary = str(frame.get("primary") or screen_id)
        scored.append({
            "path": str(frame.get("path") or ""),
            "weak_label": weak[key]["label"],
            "reviewed_base_label": base,
            "reviewed_primary_label": primary,
            "screen_id": screen_id,
            "primary": frame_primary,
            "known": bool(frame.get("known")),
            "confidence": float(frame.get("confidence") or 0.0),
            "reason": str(frame.get("reason") or ""),
            "verdict": str((correction or {}).get("verdict") or "agree"),
            "reason_review": str((correction or {}).get("reason") or ""),
        })

    calibers = {
        "weak_base": ("weak_label", "screen_id"),
        "weak_primary": ("weak_label", "primary"),
        "reviewed_base": ("reviewed_base_label", "screen_id"),
        "reviewed_primary": ("reviewed_primary_label", "primary"),
    }
    summary: dict[str, Any] = {}
    errors: dict[str, list[dict[str, Any]]] = {}
    for name, (truth_key, pred_key) in calibers.items():
        hits = [row for row in scored if row[pred_key] == row[truth_key]]
        misses = [row for row in scored if row[pred_key] != row[truth_key]]
        summary[name] = {
            "samples": len(scored),
            "hits": len(hits),
            "rate": _rate(len(hits), len(scored)),
        }
        errors[name] = [
            {
                "path": row["path"],
                "truth": row[truth_key],
                "predicted": row[pred_key],
                "known": row["known"],
                "confidence": row["confidence"],
                "verdict": row["verdict"],
            }
            for row in misses
        ]

    report = {
        "schema_version": 1,
        "mode": "astralpilot_reviewed_caliber_scores",
        "manifest": args.manifest,
        "eval": args.eval,
        "corrections": args.corrections,
        "corrections_applied": len(corrections),
        "frames_scored": len(scored),
        "frames_missing_from_manifest": missing_from_manifest,
        "integrity_problems": integrity,
        "calibers": summary,
        "errors": errors,
        "per_frame": scored,
        "limitations": [
            "人工复核口径只逐帧目视复核了模型与弱标签不一致的帧；一致帧按 agree 处理，未逐帧目视。",
            "206 帧与模板同属一个采集会话，不构成跨会话泛化证据。",
            "评测集 manifest 的标签未被改动；复核真值是叠加层。",
        ],
    }
    if args.out:
        out = Path(args.out)
        if not out.is_absolute():
            out = root / out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps({
        "frames_scored": len(scored),
        "corrections_applied": len(corrections),
        "calibers": summary,
        "integrity_problems": len(integrity),
        "frames_missing_from_manifest": len(missing_from_manifest),
        "out": str(out) if args.out else None,
    }, ensure_ascii=False, indent=2))
    if integrity or missing_from_manifest:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
