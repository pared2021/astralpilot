import json
from pathlib import Path

ROOT = Path("D:/xiix")
TITLES = json.loads((ROOT / "data/reports/round17/corpus_titles.json").read_text(encoding="utf-8"))
MAN = json.loads((ROOT / "data/reports/round17/manifest_weak_186.json").read_text(encoding="utf-8"))
by_frame = {r["frame"]: r for r in TITLES}
counts = {}
for frame in MAN["frames"]:
    rel = str((ROOT / frame["path"]).relative_to(ROOT))
    row = by_frame.get(rel)
    if row is None:
        continue
    texts = {t["text"] for t in row["texts"]}
    key = (frame["label"], "旅情事记" in "".join(texts), "任务" in "".join(texts))
    counts[key] = counts.get(key, 0) + 1
for key in sorted(counts, key=lambda k: -counts[k]):
    print(key, counts[key])
