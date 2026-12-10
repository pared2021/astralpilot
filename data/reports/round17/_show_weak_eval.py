import json
from pathlib import Path

ROOT = Path("D:/xiix")
d = json.loads((ROOT / "data/reports/round17/eval_weak_206.json").read_text(encoding="utf-8"))
s = d["summary"]
print("samples", s["samples"], "top1", s["screen_match_rate"], "known", s["known_match_rate"])
for label, v in s["labels"].items():
    print("  {:<16} {:>3}/{:<3} rate={:<8} conf={:<8} preds={}".format(
        label, v["screen_match"], v["samples"], v["screen_match_rate"],
        v["mean_confidence"], json.dumps(v["predictions"], ensure_ascii=False)))
