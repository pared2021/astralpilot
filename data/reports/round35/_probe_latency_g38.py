#!/usr/bin/env python3
"""round35 延迟 A/B：本轮新增的「已知」闸门是否带来延迟回退。

口径与 round34 一致：产品真实策略（bootstrap.build_perception，不强制 OCR），
16 帧 round13 v2 干净集。

A/B 的隔离方式：只切换 FusionConfig.min_known_confidence（0.45 开 / 0.0 关），
其余（感知、界面图、素材、模型）完全相同 -> 差值就是本轮新增分支的净开销。
"""
from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(r"D:\xiix")
sys.path.insert(0, str(ROOT))

from astralpilot.cognition.state import FusionConfig, StateEstimator  # noqa: E402
from astralpilot.core.config import Config  # noqa: E402
from astralpilot.core.types import Frame  # noqa: E402
from astralpilot.perception.assets import AssetStore  # noqa: E402
from astralpilot.runtime.bootstrap import build_perception, build_screen_graph  # noqa: E402

MANIFEST = ROOT / "data/reports/round13/manifest_clean_v2.json"


def read_frame(path: Path) -> Frame:
    import cv2

    image = cv2.imread(str(path))
    if image is None:
        raise SystemExit(f"读不出帧：{path}")
    return Frame(image=image)


def measure(cfg, graph, perception, frames, threshold: float) -> list[dict]:
    estimator = StateEstimator(graph, FusionConfig(min_known_confidence=threshold))
    rows: list[dict] = []
    for spec in frames:
        frame = read_frame(Path(spec["path"]))
        started = time.perf_counter()
        perc = perception.perceive(frame)
        estimate = estimator.estimate(perc)
        wall = (time.perf_counter() - started) * 1000
        rows.append({
            "name": Path(spec["path"]).name,
            "wall_ms": round(wall, 3),
            "screen_id": estimate.screen_id,
            "known": bool(estimate.known),
            "confidence": round(float(estimate.confidence), 4),
            "ocr_ran": bool(perc.elapsed_ms.get("ocr_full")),
            "elapsed_ms": {k: round(float(v), 2) for k, v in perc.elapsed_ms.items()},
        })
    return rows


def stats(rows: list[dict]) -> dict:
    values = sorted(row["wall_ms"] for row in rows)
    return {
        "samples": len(values),
        "p50": round(statistics.median(values), 2),
        "p90": round(values[max(0, int(len(values) * 0.9) - 1)], 2),
        "max": round(max(values), 2),
        "mean": round(statistics.fmean(values), 2),
        "ocr_frames": sum(1 for row in rows if row["ocr_ran"]),
    }


def main() -> int:
    cfg = Config.load()
    graph = build_screen_graph(cfg)
    store = AssetStore(root=(ROOT / "assets/templates").resolve(), namespaces=("real",))
    store.load_index(force=True)
    perception = build_perception(cfg, store, graph)
    frames = json.loads(MANIFEST.read_text(encoding="utf-8"))["frames"]

    gate_on = measure(cfg, graph, perception, frames, 0.45)
    gate_off = measure(cfg, graph, perception, frames, 0.0)

    on_stats, off_stats = stats(gate_on), stats(gate_off)
    changed = [
        {"name": a["name"], "on": {k: a[k] for k in ("screen_id", "known", "confidence")},
         "off": {k: b[k] for k in ("screen_id", "known", "confidence")}}
        for a, b in zip(gate_on, gate_off)
        if (a["screen_id"], a["known"]) != (b["screen_id"], b["known"])
    ]
    payload = {
        "schema_version": 1,
        "mode": "astralpilot_latency_ab",
        "manifest": "data/reports/round13/manifest_clean_v2.json",
        "policy": "产品真实策略（不强制 OCR）",
        "gate_on": on_stats,
        "gate_off": off_stats,
        "delta_p50_ms": round(on_stats["p50"] - off_stats["p50"], 2),
        "verdict": (
            "本轮改动是纯判定分支（无 IO、无模型调用），差值应落在同机噪声范围内"
        ),
        "changed_frames": changed,
        "frames_on": gate_on,
        "frames_off": gate_off,
    }
    dest = ROOT / "data/reports/round35/product_policy_latency_g38.json"
    dest.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: payload[k] for k in ("gate_on", "gate_off", "delta_p50_ms")}, ensure_ascii=False, indent=2))
    print("changed:", json.dumps(changed, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
