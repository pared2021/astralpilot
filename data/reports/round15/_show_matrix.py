"""round15：打印真实模板分数矩阵 + 当前阈值，标出可降阈值的候选（带负对照）。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PROBE = ROOT / "data" / "reports" / "round15" / "_probe_no_ocr_matrix.json"


def main() -> int:
    data = json.loads(PROBE.read_text(encoding="utf-8"))
    thresholds = {}
    try:
        import yaml
        thresholds = (yaml.safe_load((ROOT / "assets/templates/thresholds.yaml").read_text(encoding="utf-8"))
                      or {}).get("thresholds") or {}
    except Exception:
        thresholds = {}
    index = {}
    try:
        import yaml
        for item in (yaml.safe_load((ROOT / "assets/templates/real/index.yaml").read_text(encoding="utf-8"))
                     or {}).get("templates") or []:
            index[item["template_id"]] = item.get("screen_id")
    except Exception:
        index = {}
    labels = sorted(data["by_label"])
    print("template | screen | thr | " + " | ".join(labels))
    for tid, info in data["template_matrix"].items():
        thr = thresholds.get(tid)
        cells = " | ".join(f"{info['per_label_max'].get(l, 0.0):.4f}" for l in labels)
        print(f"{tid} | {index.get(tid, '?')} | {thr} | {cells}")
    print()
    print("by_label:", json.dumps(data["by_label"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())