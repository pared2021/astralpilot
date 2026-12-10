import json
from pathlib import Path

ROOT = Path("D:/xiix")
frames = json.loads((ROOT / "data/reports/round04/frozen_test_set.json").read_text(encoding="utf-8"))["frames"]
labeled = {}
for spec in frames:
    labeled[str(Path(spec["path"]).resolve()).lower()] = spec["label"]
corpus = sorted((ROOT / "data/real_frames").rglob("*.png"))
print("labeled sample:", list(labeled.items())[:2])
for path in corpus[:3]:
    key = str(path.resolve()).lower()
    print(path.name, "->", key, "in labeled:", key in labeled)
