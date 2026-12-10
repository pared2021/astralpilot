"""打印 round13 评测汇总对比（只读）。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

FILES = [
    ("v1_before_g8_round04", "data/reports/round04/eval_clean_after_ood.json"),
    ("v1_after_g8", "data/reports/round13/eval_clean_v1_after_g8.json"),
    ("v2_heldout_after_g8", "data/reports/round13/eval_clean_v2.json"),
]


def main() -> int:
    for title, rel in FILES:
        path = ROOT / rel
        if not path.exists():
            print("[skip] " + title + ": " + str(path) + " missing")
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        s = data["summary"]
        print("=== " + title + " ===")
        print("  samples", s["samples"], "top1", s["screen_match_rate"],
              "known", s["known_match_rate"], "preds", json.dumps(s["predictions"], ensure_ascii=False))
        for label, v in s["labels"].items():
            line = "    {:<16} n={:<3} match={:<3} rate={:<8} conf={} ms={} preds={}".format(
                label, v["samples"], v["screen_match"], v["screen_match_rate"],
                v["mean_confidence"], v["mean_wall_ms"],
                json.dumps(v["predictions"], ensure_ascii=False))
            print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())