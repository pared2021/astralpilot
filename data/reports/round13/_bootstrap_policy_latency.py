"""round13：产品真实感知配置下的延迟与准确率（bootstrap.build_perception 的真实配置）。

上一版用 RealPerceptionRunner，它的 PerceptionConfig 里 force_ocr_every=1，
等于每帧强制全屏 OCR，不代表产品。��里改用 bootstrap 的真实配置。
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

from astralpilot.cognition.state import FusionConfig, StateEstimator  # noqa: E402
from astralpilot.core.config import Config  # noqa: E402
from astralpilot.perception.assets import AssetStore  # noqa: E402
from astralpilot.runtime.bootstrap import build_perception, build_screen_graph  # noqa: E402

ROUND = ROOT / "data" / "reports" / "round13"


def main() -> int:
    cfg = Config.load()
    graph = build_screen_graph(cfg)
    store = AssetStore(root=Path("assets/templates").resolve(), namespaces=("real",))
    store.load_index(force=True)
    perception = build_perception(cfg, store, graph)
    estimator = StateEstimator(graph, FusionConfig())

    manifest = json.loads((ROUND / "manifest_clean_v2.json").read_text(encoding="utf-8"))
    rows = []
    for index, spec in enumerate(manifest["frames"], start=1):
        frame = read_frame(Path(spec["path"]))
        started = time.perf_counter()
        perc = perception.perceive(frame)          # 产品真实策略
        estimate = estimator.estimate(perc)
        wall = (time.perf_counter() - started) * 1000
        rows.append({
            "seq": index,
            "label": spec["label"],
            "screen_id": estimate.primary,
            "known": bool(estimate.known),
            "wall_ms": round(wall, 2),
            "elapsed_ms": {k: round(float(v), 2) for k, v in (perc.elapsed_ms or {}).items()},
            "ocr_ran": bool(perc.texts),
        })
    walls = [r["wall_ms"] for r in rows]
    ordered = sorted(walls)

    def pct(p: float) -> float:
        return ordered[min(len(ordered) - 1, max(0, int(round(p * (len(ordered) - 1)))))]

    top1 = sum(1 for r in rows if r["screen_id"] == r["label"])
    out = {
        "mode": "bootstrap_product_policy_latency",
        "config": {
            "perception": cfg.section("perception"),
            "ocr": cfg.section("perception.ocr"),
        },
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
        "frames": rows,
    }
    (ROUND / "bootstrap_policy_latency.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "frames"}, ensure_ascii=False, indent=2))
    for row in rows:
        print(f"  seq={row['seq']:>2} {row['label']:<16} -> {str(row['screen_id']):<16} "
              f"wall={row['wall_ms']:>8.1f}ms ocr_ran={row['ocr_ran']} {row['elapsed_ms']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
