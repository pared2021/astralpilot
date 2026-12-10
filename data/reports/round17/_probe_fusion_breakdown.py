"""round17：对三张"输错"的帧逐个拆解融合证据（哪些界面得分、被谁否决）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path("D:/xiix")
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

from astralpilot.core.config import Config  # noqa: E402
from astralpilot.core.types import Frame  # noqa: E402
from astralpilot.cognition.state import FusionConfig, StateEstimator  # noqa: E402
from astralpilot.perception.assets import AssetStore  # noqa: E402
from astralpilot.perception.fusion import PerceptionConfig, PerceptionEngine  # noqa: E402
from astralpilot.perception.matcher import MatcherConfig, TemplateMatcher  # noqa: E402
from astralpilot.runtime.bootstrap import build_screen_graph  # noqa: E402

MANIFEST = json.loads((ROOT / "data/reports/round17/manifest_weak_186.json").read_text(encoding="utf-8"))
by_label = {}
for frame in MANIFEST["frames"]:
    by_label.setdefault(frame["label"], []).append(frame)

cfg = Config.load()
graph = build_screen_graph(cfg)
store = AssetStore(root=Path("assets/templates").resolve(), namespaces=("real",))
store.load_index(force=True)
matcher = TemplateMatcher(store, MatcherConfig(default_threshold=0.70))
engine = PerceptionEngine(store, graph, matcher, None, None,
                           PerceptionConfig(enable_template=True, enable_ocr=False, enable_nn=True))
estimator = StateEstimator(graph, FusionConfig())

for label in ("phone_menu", "task_menu", "map"):
    spec = by_label[label][0]
    image = cv2.imread(spec["path"])
    frame = Frame(image=image)
    perc = engine.perceive(frame)
    est = estimator.estimate(perc)
    print("===", label, Path(spec["path"]).name, "->", est.screen_id, est.confidence, "known", est.known)
    print("   hits:", [(h.template_id.split("/")[-1], round(h.score, 3)) for h in perc.templates[:5]])
    print("   nn:", None if perc.nn is None else dict(list(perc.nn.labels.items())[:4]))
    rows = sorted(estimator._last_breakdown, key=lambda b: -b.total)
    for row in rows[:6]:
        print("   {:<16} total={:<8} tpl={:<8} nn={:<7} veto={} {}".format(
            row.screen_id, round(row.total, 4), round(row.template, 4), round(row.nn, 4),
            row.veto, "; ".join(row.evidence[:3])))
