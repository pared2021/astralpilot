"""识别层诊断：逐界面量化"哪些锚点匹配不上、哪些锚点跨界面误检、每步耗时多少"。

这是"认一认"出问题时唯一可靠的定位手段——不看猜测，只看每个模板在每个界面上的真实得分。

运行：
    python scripts/diagnose_perception.py                 # 全部界面
    python scripts/diagnose_perception.py --screen world  # 单个界面
    python scripts/diagnose_perception.py --ocr           # 附带 OCR 结果与耗时
"""

from __future__ import annotations

import argparse
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

from astralpilot.core.types import Frame  # noqa: E402
from astralpilot.perception.assets import AssetStore  # noqa: E402
from astralpilot.perception.matcher import MatcherConfig, TemplateMatcher  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--screen", default="")
    ap.add_argument("--ocr", action="store_true")
    ap.add_argument("--threshold", type=float, default=0.70)
    ap.add_argument("--top", type=int, default=6)
    a = ap.parse_args()

    from mockgame.env import MockHSREnv

    env = MockHSREnv(seed=0, scenario="sandbox")
    env.reset()
    store = AssetStore(namespaces=("mock",))
    store.load_index(force=True)
    matcher = TemplateMatcher(store, MatcherConfig(default_threshold=a.threshold, use_pyramid=True))
    stats = store.stats()
    print(f"素材库: {stats['templates']} 模板, 缺失 {len(stats['missing_files'])}")

    screens = [a.screen] if a.screen else [s for s in env.SCREEN_IDS if s != "unknown"]
    if a.ocr:
        from astralpilot.perception.ocr import OcrConfig, OcrEngine

        ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
        print("OCR 可用:", ocr.available)

    false_pos: dict[str, list[str]] = defaultdict(list)
    miss: dict[str, list[str]] = defaultdict(list)
    t_all = []

    for sid in screens:
        env.force_screen(sid)
        img = env.render()
        f = Frame(image=img, seq=1, source="mock")
        truth_ids = {an["template_id"] for an in (env.step(__import__("astralpilot.core.types",
                   fromlist=["Action"]).Action.noop()).info.get("anchors") or [])}
        t0 = time.perf_counter()
        hits = matcher.match_many(f, use_expected_rect=True, threshold=a.threshold)
        dt = (time.perf_counter() - t0) * 1000
        t_all.append(dt)

        hit_ids = {h.template_id: h for h in hits}
        matched = sorted(set(hit_ids) & truth_ids)
        missed = sorted(truth_ids - set(hit_ids))
        foreign = sorted(set(hit_ids) - truth_ids)
        print(f"\n=== {sid}  真值锚点 {len(truth_ids)}  命中 {len(matched)}  "
              f"漏检 {len(missed)}  跨界面误检 {len(foreign)}  耗时 {dt:.0f}ms")
        if missed:
            for tid in missed[:8]:
                best = matcher.match_one(f, tid, threshold=0.0)
                sc = max((h.score for h in best), default=0.0)
                print(f"   漏检 {tid:<40} 最高得分 {sc:.3f}")
            miss[sid] = missed
        if foreign:
            for tid in foreign[:a.top]:
                h = hit_ids[tid]
                owner = store.get(tid).screen_id
                print(f"   误检 {tid:<40} score={h.score:.3f} 属于界面[{owner}] rect={h.rect.as_tuple()}")
            false_pos[sid] = foreign
        if matched:
            top = sorted((hit_ids[t] for t in matched), key=lambda h: -h.score)[:3]
            print("   命中Top3: " + ", ".join(f"{h.template_id.split('/')[-1]}={h.score:.3f}" for h in top))
        if a.ocr:
            t0 = time.perf_counter()
            texts = ocr.recognize(f, force=True)
            print(f"   OCR {len(texts)} 条 / {(time.perf_counter()-t0)*1000:.0f}ms: "
                  + ", ".join(repr(t.text[:12]) for t in texts[:8]))

    # 汇总：最容易造成跨界面误检的模板
    print("\n" + "=" * 88)
    print(f"匹配耗时: 均值 {np.mean(t_all):.0f}ms  中位 {np.median(t_all):.0f}ms  "
          f"最大 {np.max(t_all):.0f}ms  (帧数 {len(t_all)})")
    cnt: dict[str, int] = defaultdict(int)
    for sid, lst in false_pos.items():
        for tid in lst:
            cnt[tid] += 1
    if cnt:
        print("跨界面误检排行（该模板在多少个别的界面上被误命中）:")
        for tid, n in sorted(cnt.items(), key=lambda kv: -kv[1])[:14]:
            own = store.get(tid).screen_id
            size = store.get(tid).size
            print(f"   {tid:<42} 误检 {n:>2} 个界面  属于[{own}]  尺寸 {size[0]}x{size[1]}")
    if miss:
        tot = sum(len(v) for v in miss.values())
        print(f"漏检锚点总数: {tot}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
