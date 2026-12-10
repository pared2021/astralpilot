"""round15：打印运行时 ROI 口径的判别力表（含带标签帧的正/负归属）。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PROBE = ROOT / "data" / "reports" / "round15" / "_probe_roi_calibration.json"


def main() -> int:
    data = json.loads(PROBE.read_text(encoding="utf-8"))
    print("corpus", data["corpus_frames"])
    for tid, v in data["templates"].items():
        line = ("{:<48} thr={:<6} hit[{:<7}..{:<7}] n={:<4} negmax={:<7}"
                " hitlabels={} neglabels={} -> {}").format(
            tid, v["current_threshold"], str(v["hit_min"]), str(v["hit_max"]),
            v["hits_ge_0_80"], v["negative_max"],
            v["hit_labels"], v["negative_labels"], v["verdict"])
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())