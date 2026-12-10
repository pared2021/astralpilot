"""汇总冻结集基线评测：四个统计阈值 vs 目标提示词建议值。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

PROPOSED = {
    "screen_top1_min": 0.95,
    "key_button_recall_min": 0.99,
    "unknown_reject_min": 0.99,
    "frame_latency_ms_max": 200.0,
}


def load(name: str) -> dict:
    return json.loads((ROOT / "data/reports/round04" / name).read_text(encoding="utf-8"))


def latency_stats(values: list[float]) -> dict:
    if not values:
        return {"count": 0}
    ordered = sorted(values)
    def pct(p: float) -> float:
        index = min(len(ordered) - 1, max(0, int(round(p * (len(ordered) - 1)))))
        return ordered[index]
    return {
        "count": len(ordered),
        "mean_ms": round(sum(ordered) / len(ordered), 2),
        "p50_ms": round(pct(0.50), 2),
        "p90_ms": round(pct(0.90), 2),
        "max_ms": round(ordered[-1], 2),
    }


out = {"proposed_thresholds": PROPOSED, "splits": {}}
for split, filename in (("clean", "eval_clean.json"), ("full", "eval_full.json")):
    report = load(filename)
    summary = report["summary"]
    nn = report["nn_summary"]
    walls = [float(f.get("wall_ms") or 0.0) for f in report["frames"] if not f.get("error")]
    per_label = {}
    for label, stats in (summary.get("labels") or {}).items():
        per_label[label] = {
            "samples": stats["samples"],
            "screen_match_rate": stats["screen_match_rate"],
            "known_match_rate": stats["known_match_rate"],
            "mean_confidence": stats["mean_confidence"],
            "mean_wall_ms": stats["mean_wall_ms"],
            "predictions": stats["predictions"],
        }
    unknown_frames = [f for f in report["frames"] if str(f.get("screen_id") or "") in {"", "unknown"}]
    out["splits"][split] = {
        "manifest": filename,
        "samples": summary["samples"],
        "screen_match": summary["screen_match"],
        "screen_match_rate": summary["screen_match_rate"],
        "known_match_rate": summary["known_match_rate"],
        "mean_confidence": summary["mean_confidence"],
        "latency": latency_stats(walls),
        "per_label": per_label,
        "nn": {
            "model_labels": nn.get("model_labels"),
            "supported_samples": nn.get("supported_samples"),
            "unsupported_samples": nn.get("unsupported_samples"),
            "supported_top1_accuracy": nn.get("supported_top1_accuracy"),
            "supported_known_match_rate": nn.get("supported_known_match_rate"),
            "open_set_rejection_rate": (nn.get("ood") or {}).get("open_set_rejection_rate"),
            "open_set_false_accepts": (nn.get("ood") or {}).get("open_set_false_accepts"),
            "ece": (nn.get("calibration") or {}).get("ece"),
        },
        "fusion_rejected_as_unknown": {
            "count": len(unknown_frames),
            "rate": round(len(unknown_frames) / len(report["frames"]), 6) if report["frames"] else None,
            "labels": sorted({str(f.get("label")) for f in unknown_frames}),
        },
        "error_count": report.get("error_count"),
    }

print(json.dumps(out, ensure_ascii=False, indent=2))
(ROOT / "data/reports/round04/baseline_summary.json").write_text(
    json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
