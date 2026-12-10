"""round04 基线分析：四个统计阈值的实测值 + 根因归因 + 冻结建议。

输入：
- data/reports/round04/eval_clean.json / eval_full.json（离线评测原始结果）
- data/reports/round04/frozen_test_set.json（冻结测试集与污染划分）
- assets/screens/screens.yaml（界面图锚点/关键词）

输出：
- data/reports/round04/baseline_metrics.json（机器可读）
只读，不连游戏、不发送输入。
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[3]
ROUND = ROOT / "data/reports/round04"

PROPOSED = {
    "screen_top1_min": 0.95,
    "key_anchor_recall_min": 0.99,
    "unknown_reject_min": 0.99,
    "frame_latency_ms_max": 200.0,
}


def screen_graph() -> dict[str, Any]:
    data = yaml.safe_load((ROOT / "assets/screens/screens.yaml").read_text(encoding="utf-8"))
    return data.get("screens") or {}


def anchor_stats(graph: dict[str, Any]) -> dict[str, Any]:
    mock_only: list[str] = []
    real_backed: list[str] = []
    anchor_total = 0
    real_anchor_total = 0
    for sid, node in graph.items():
        anchors = list((node.get("anchors") or {}).keys())
        anchor_total += len(anchors)
        real_anchors = [a for a in anchors if str(a).startswith("real/")]
        real_anchor_total += len(real_anchors)
        if not real_anchors and anchors:
            mock_only.append(sid)
        elif real_anchors:
            real_backed.append(sid)
    return {
        "screens": len(graph),
        "anchor_total": anchor_total,
        "real_anchor_total": real_anchor_total,
        "mock_only_screens": sorted(mock_only),
        "real_backed_screens": sorted(real_backed),
        "mock_only_ratio": round(len(mock_only) / len(graph), 4) if graph else None,
    }


def analyze(split: str, filename: str, graph: dict[str, Any]) -> dict[str, Any]:
    report = json.loads((ROUND / filename).read_text(encoding="utf-8"))
    frames = report["frames"]
    n = len(frames)

    top1 = sum(1 for f in frames if str(f.get("screen_id")) == str(f.get("label")))
    rejected = sum(1 for f in frames if str(f.get("screen_id")) in {"", "unknown"})

    # OCR 关键词召回：真实界面 OCR 文本里是否命中该界面的关键词
    # 同时判定"标签是否与界面图定义自洽"：标签的关键词出现在该帧 OCR 文本里，
    # 说明这张图确实属于图里描述的那个类别；否则标签与本体对不上（见目视复核）。
    keyword_hit = 0
    keyword_total = 0
    self_consistent: list[dict[str, Any]] = []
    keyword_detail: dict[str, Any] = {}
    for frame in frames:
        label = str(frame.get("label") or "")
        node = graph.get(label) or {}
        keywords = [str(k) for k in (node.get("keywords") or []) if str(k).strip()]
        texts = [str(t.get("text") or "") for t in (frame.get("ocr") or [])]
        blob = " ".join(texts).replace(" ", "")
        if not keywords:
            continue
        keyword_total += 1
        hit = [k for k in keywords if k.replace(" ", "") in blob]
        if hit:
            keyword_hit += 1
        detail = keyword_detail.setdefault(label, {"frames": 0, "hit": 0, "keywords": keywords})
        detail["frames"] += 1
        detail["hit"] += int(bool(hit))
        self_consistent.append({
            "label": label,
            "screen_id": str(frame.get("screen_id")),
            "label_self_consistent": bool(hit),
            "matched_keywords": hit,
        })

    # 真实锚点召回：该界面声明的 real/ 锚点是否被模板命中
    anchor_hit = 0
    anchor_total_frames = 0
    for frame in frames:
        label = str(frame.get("label") or "")
        node = graph.get(label) or {}
        anchors = [a for a in (node.get("anchors") or {}) if str(a).startswith("real/")]
        if not anchors:
            continue
        anchor_total_frames += 1
        hits = {str(t.get("template_id")): float(t.get("score") or 0.0) for t in (frame.get("templates") or [])}
        if any(hits.get(a, 0.0) >= 0.70 for a in anchors):
            anchor_hit += 1

    consistent = [row for row in self_consistent if row["label_self_consistent"]]
    inconsistent = [row for row in self_consistent if not row["label_self_consistent"]]
    consistent_top1 = sum(1 for row in consistent if row["screen_id"] == row["label"])
    inconsistent_top1 = sum(1 for row in inconsistent if row["screen_id"] == row["label"])

    walls = [float(f.get("wall_ms") or 0.0) for f in frames]
    ordered = sorted(walls)
    def pct(p: float) -> float:
        return ordered[min(len(ordered) - 1, max(0, int(round(p * (len(ordered) - 1)))))] if ordered else 0.0

    nn = report.get("nn_summary") or {}
    ood = nn.get("ood") or {}
    per_label = {}
    for label in sorted({str(f.get("label")) for f in frames}):
        subset = [f for f in frames if str(f.get("label")) == label]
        per_label[label] = {
            "samples": len(subset),
            "top1": sum(1 for f in subset if str(f.get("screen_id")) == label),
            "predictions": dict(Counter(str(f.get("screen_id")) for f in subset)),
        }
    return {
        "samples": n,
        "screen_top1": top1,
        "screen_top1_rate": round(top1 / n, 6) if n else None,
        "rejected_as_unknown": rejected,
        "rejected_rate": round(rejected / n, 6) if n else None,
        "ocr_keyword_recall": round(keyword_hit / keyword_total, 6) if keyword_total else None,
        "ocr_keyword_frames": keyword_total,
        "ocr_keyword_detail": keyword_detail,
        "real_anchor_recall": round(anchor_hit / anchor_total_frames, 6) if anchor_total_frames else None,
        "real_anchor_frames": anchor_total_frames,
        "label_self_consistent_subset": {
            "frames": len(consistent),
            "top1": consistent_top1,
            "top1_rate": round(consistent_top1 / len(consistent), 6) if consistent else None,
            "labels": sorted({row["label"] for row in consistent}),
        },
        "label_ontology_mismatch_subset": {
            "frames": len(inconsistent),
            "top1": inconsistent_top1,
            "labels": sorted({row["label"] for row in inconsistent}),
            "note": "标签的关键词没出现在该帧 OCR 文本里 → 标签与界面图定义对不上（目视复核：这些帧是真实标题屏，图里没有对应节点）",
        },
        "nn_supported_samples": nn.get("supported_samples"),
        "nn_top1_accuracy": nn.get("supported_top1_accuracy"),
        "nn_open_set_rejection_rate": ood.get("open_set_rejection_rate"),
        "nn_open_set_false_accepts": ood.get("open_set_false_accepts"),
        "nn_ece": (nn.get("calibration") or {}).get("ece"),
        "latency_forced_ocr_ms": {
            "mean": round(sum(walls) / len(walls), 2) if walls else None,
            "p50": round(pct(0.50), 2),
            "p90": round(pct(0.90), 2),
            "max": round(ordered[-1], 2) if ordered else None,
        },
        "per_label": per_label,
        "error_count": report.get("error_count"),
    }


def main() -> int:
    graph = screen_graph()
    frozen = json.loads((ROUND / "frozen_test_set.json").read_text(encoding="utf-8"))
    out: dict[str, Any] = {
        "schema_version": 1,
        "mode": "round04_baseline_metrics",
        "proposed_thresholds": PROPOSED,
        "threshold_note": "目标提示词 §1 的阈值为建议值，需本基线实测后由用户确认冻结；本轮不建议直接冻结建议值。",
        "frozen_test_set": {
            "total": frozen["counts"]["total"],
            "clean": frozen["counts"]["clean"],
            "contaminated": frozen["counts"]["contaminated"],
            "by_label": frozen["counts"]["by_label"],
            "clean_by_label": frozen["counts"]["clean_by_label"],
        },
        "screen_graph": anchor_stats(graph),
        "splits": {
            "clean": analyze("clean", "eval_clean.json", graph),
            "full": analyze("full", "eval_full.json", graph),
        },
    }
    clean = out["splits"]["clean"]
    full = out["splits"]["full"]
    out["threshold_verdict"] = {
        "screen_top1_clean": {
            "measured": clean["screen_top1_rate"],
            "required": PROPOSED["screen_top1_min"],
            "pass": (clean["screen_top1_rate"] or 0) >= PROPOSED["screen_top1_min"],
        },
        "screen_top1_full_contaminated": {
            "measured": full["screen_top1_rate"],
            "note": "污染集（进过训练）明显更高，说明差距来自训练记忆而非泛化能力",
        },
        "key_anchor_recall_clean": {
            "measured": clean["real_anchor_recall"],
            "required": PROPOSED["key_anchor_recall_min"],
            "pass": (clean["real_anchor_recall"] or 0) >= PROPOSED["key_anchor_recall_min"],
            "note": "真实命名空间的锚点几乎没有，所以这个指标目前不可用（分母接近 0）",
        },
        "unknown_reject_clean": {
            "measured_nn": clean["nn_open_set_rejection_rate"],
            "measured_fusion": clean["rejected_rate"],
            "required": PROPOSED["unknown_reject_min"],
            "pass": (clean["nn_open_set_rejection_rate"] or 0) >= PROPOSED["unknown_reject_min"],
            "note": "NN 层开集拒识为 0（把未见过界面判成 known）；融合层靠 OCR/关键词兜住了部分",
        },
        "frame_latency_ms_clean": {
            "measured_p50": clean["latency_forced_ocr_ms"]["p50"],
            "required_max": PROPOSED["frame_latency_ms_max"],
            "pass": (clean["latency_forced_ocr_ms"]["p50"] or 1e9) <= PROPOSED["frame_latency_ms_max"],
            "note": "评测模式每帧强制 need_ocr=True；OCR 占 96% 耗时",
        },
    }
    (ROUND / "baseline_metrics.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "screen_graph": out["screen_graph"],
        "clean": {k: v for k, v in clean.items() if k not in {"per_label", "ocr_keyword_detail"}},
        "verdict": out["threshold_verdict"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
