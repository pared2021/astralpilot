"""产品真实感知策略下的延迟与准确率（不强制每帧 OCR）。

对照评测脚本 scripts/evaluate_real_samples.py 的 need_ocr=True（每帧强制全屏 OCR）：
本脚本用引擎自身的预算策略（OCR 只在需要时触发），测出产品实际路径的数字，
用来判断 200ms 预算到底卡在哪、砍掉 OCR 后还剩多少准确率。
只读，不连游戏、不发送输入。
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from scripts.audit_missing_target_frames import read_frame  # noqa: E402
from scripts.verify_real_mode import RealPerceptionRunner  # noqa: E402

ROUND = ROOT / "data/reports/round04"


def main() -> int:
    manifest = json.loads((ROUND / "manifest_clean.json").read_text(encoding="utf-8"))
    frames_spec = manifest["frames"]
    runner = RealPerceptionRunner("assets/templates", "auto")
    rows = []
    for index, spec in enumerate(frames_spec, start=1):
        frame = read_frame(Path(spec["path"]))
        started = time.perf_counter()
        perception = runner.engine.perceive(frame)          # 产品策略：不强制 OCR
        estimate = runner.estimator.estimate(perception)
        wall = (time.perf_counter() - started) * 1000
        rows.append({
            "seq": index,
            "label": spec["label"],
            "screen_id": estimate.primary,
            "known": bool(estimate.known),
            "confidence": round(float(estimate.confidence), 4),
            "wall_ms": round(wall, 2),
            "elapsed_ms": {k: round(float(v), 2) for k, v in (perception.elapsed_ms or {}).items()},
            "ocr_ran": bool(perception.texts),
        })
    walls = [r["wall_ms"] for r in rows]
    ordered = sorted(walls)

    def pct(p: float) -> float:
        return ordered[min(len(ordered) - 1, max(0, int(round(p * (len(ordered) - 1)))))]

    top1 = sum(1 for r in rows if r["screen_id"] == r["label"])
    out = {
        "mode": "product_policy_perception_latency",
        "policy": "PerceptionEngine 默认预算（OCR 仅在需要时触发），与评测脚本 need_ocr=True 对照",
        "samples": len(rows),
        "screen_top1": top1,
        "screen_top1_rate": round(top1 / len(rows), 6) if rows else None,
        "ocr_ran_frames": sum(1 for r in rows if r["ocr_ran"]),
        "latency_ms": {
            "mean": round(mean(walls), 2) if walls else None,
            "p50": round(pct(0.50), 2),
            "p90": round(pct(0.90), 2),
            "max": round(ordered[-1], 2) if ordered else None,
            "budget_ms": 200.0,
            "p50_within_budget": pct(0.50) <= 200.0,
            "p90_within_budget": pct(0.90) <= 200.0,
        },
        "per_label": {},
        "frames": rows,
    }
    for label in sorted({r["label"] for r in rows}):
        subset = [r for r in rows if r["label"] == label]
        out["per_label"][label] = {
            "samples": len(subset),
            "top1": sum(1 for r in subset if r["screen_id"] == label),
            "mean_wall_ms": round(mean(r["wall_ms"] for r in subset), 2),
        }
    (ROUND / "product_policy_latency.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "frames"}, ensure_ascii=False, indent=2))
    for row in rows:
        print(f"  seq={row['seq']:>2} {row['label']:<16} -> {str(row['screen_id']):<16} "
              f"wall={row['wall_ms']:>8.1f}ms ocr_ran={row['ocr_ran']} {row['elapsed_ms']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
