"""状态识别诊断：隔离评测「认一认 + 想一想」，逐界面给出真值 vs 估计值与打分明细。

端到端跑不通时，先用它定位问题出在识别层还是决策层——两者的修法完全不同。

运行：
    python scripts/diagnose_state.py                 # 无扰动
    python scripts/diagnose_state.py --hint          # 用真值作为 hint（测收窄候选集路径）
    python scripts/diagnose_state.py --nn            # 启用神经网络
    python scripts/diagnose_state.py --perturb       # 加扰动
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

import numpy as np  # noqa: E402

from astralpilot.cognition.screens import ScreenGraph  # noqa: E402
from astralpilot.cognition.state import FusionConfig, StateEstimator  # noqa: E402
from astralpilot.core.config import ASSETS_DIR  # noqa: E402
from astralpilot.core.types import Frame  # noqa: E402
from astralpilot.perception.assets import AssetStore  # noqa: E402
from astralpilot.perception.fusion import PerceptionConfig, PerceptionEngine  # noqa: E402
from astralpilot.perception.matcher import MatcherConfig, TemplateMatcher  # noqa: E402
from astralpilot.perception.ocr import OcrConfig, OcrEngine  # noqa: E402
from astralpilot.perception.uinet.infer import InferConfig, UiNetPredictor  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hint", action="store_true", help="用真值界面作为 hint（测候选集收窄路径）")
    ap.add_argument("--nn", action="store_true")
    ap.add_argument("--no-ocr", action="store_true")
    ap.add_argument("--perturb", action="store_true")
    ap.add_argument("--threshold", type=float, default=0.70)
    ap.add_argument("--unknown-threshold", type=float, default=0.45)
    ap.add_argument("--detail", type=int, default=12)
    ap.add_argument("--frames", default="", help="离线诊断目录里的 PNG（例如运行时存下的未知帧）")
    a = ap.parse_args()

    from mockgame.env import MockHSREnv

    env = None
    if a.frames:
        frames_dir = Path(a.frames)
        pngs = sorted(frames_dir.glob("*.png"))[:40]
        if not pngs:
            print(f"[error] {frames_dir} 下没有 PNG")
            return 2
        import cv2

        print(f"离线诊断 {len(pngs)} 帧 from {frames_dir}")
        store = AssetStore(namespaces=("mock",))
        store.load_index(force=True)
        graph = ScreenGraph.from_yaml([ASSETS_DIR / "screens" / "screens.yaml"])
        matcher = TemplateMatcher(store, MatcherConfig(default_threshold=a.threshold))
        ocr = OcrEngine(OcrConfig(enabled=not a.no_ocr, min_interval=0.0, cache_seconds=0.0))
        nn = UiNetPredictor(InferConfig(device="auto", prefer_onnx=False))
        pe = PerceptionEngine(store, graph, matcher, ocr, nn, PerceptionConfig(
            enable_nn=a.nn, enable_ocr=not a.no_ocr, force_ocr_every=1))
        se = StateEstimator(graph, FusionConfig(unknown_threshold=a.unknown_threshold))
        print(f"NN 就绪: {nn.ready}")
        print("=" * 118)
        unk = 0
        for p in pngs:
            img = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                continue
            f = Frame(image=img, seq=1, source=p.name)
            perc = pe.perceive(f, hint=None, need_ocr=False)
            est = se.estimate(perc)
            top = sorted(perc.templates, key=lambda h: -h.score)[:4]
            print(f"{p.name[-28:]:<30} primary={est.primary:<18} under={est.screen_id:<16} "
                  f"conf={est.confidence:.2f} tpl={est.sources.get('template',0):.2f} "
                  f"nn={est.sources.get('nn',0):.2f} ovl={est.sources.get('overlays')}")
            print(f"    模板Top4: " + ", ".join(f"{h.template_id.split('/',1)[1]}={h.score:.2f}" for h in top))
            print(f"    候选: {est.candidates[:4]}  OCR: {[t.text[:12] for t in perc.texts[:5]]}")
            unk += int(est.is_unknown)
        print("=" * 118)
        print(f"离线诊断完成：{len(pngs)} 帧，其中 unknown {unk} 帧 ({unk/max(1,len(pngs))*100:.0f}%)")
        return 0

    env = MockHSREnv(seed=0, scenario="sandbox")
    env.reset()
    if a.perturb:
        env.set_perturbation(brightness=0.08, noise_sigma=3.0, ui_shift_px=4, jpeg_quality=80)

    store = AssetStore(namespaces=("mock",))
    store.load_index(force=True)
    graph = ScreenGraph.from_yaml([ASSETS_DIR / "screens" / "screens.yaml"])
    matcher = TemplateMatcher(store, MatcherConfig(default_threshold=a.threshold))
    ocr = OcrEngine(OcrConfig(enabled=not a.no_ocr, min_interval=0.0, cache_seconds=0.0))
    nn = UiNetPredictor(InferConfig(device="auto", prefer_onnx=False))
    perc_engine = PerceptionEngine(store, graph, matcher, ocr, nn, PerceptionConfig(
        enable_nn=a.nn, enable_ocr=not a.no_ocr, force_ocr_every=1))
    est_engine = StateEstimator(graph, FusionConfig(unknown_threshold=a.unknown_threshold))

    print(f"配置: nn={'on' if a.nn else 'off'} ocr={'off' if a.no_ocr else 'on'} "
          f"hint={'on' if a.hint else 'off'} perturb={'on' if a.perturb else 'off'} "
          f"tpl_thr={a.threshold} unknown_thr={a.unknown_threshold}")
    print(f"神经网络就绪: {nn.ready}" + (f" ({len(nn.labels)} 类)" if nn.ready else f" ({nn.load_error[:80]})"))
    print("=" * 118)
    print(f"{'真值界面':<18}{'估计':<18}{'置信':>6} {'tpl':>6}{'ocr':>6}{'nn':>6} "
          f"{'ms':>7}  {'结果':<6} 次优候选")
    print("-" * 118)

    rows = []
    t_total = 0.0
    for sid in [s for s in env.SCREEN_IDS if s != "unknown"]:
        env.force_screen(sid)
        img = env.render()
        f = Frame(image=img, seq=1, source="mock")
        hint = [sid] + graph.neighbors(sid) if a.hint else None
        t0 = time.perf_counter()
        perc = perc_engine.perceive(f, hint=hint, need_ocr=False)
        est = est_engine.estimate(perc, hint=[sid] if a.hint else None)
        dt = (time.perf_counter() - t0) * 1000
        t_total += dt
        # 真值口径必须与引擎一致：叠加层优先的 primary（mock 自己的 screen_id 就是这个语义）
        truth = env.screen_id
        predicted = est.primary
        ok = predicted == truth
        src = est.sources
        cands = [c for c in est.candidates if c[0] != sid][:2]
        rows.append((sid, truth, predicted, ok, dt, est.confidence, src))
        print(f"{sid:<18}{predicted:<18}{est.confidence:>6.2f} "
              f"{src.get('template',0):>6.2f}{src.get('ocr',0):>6.2f}{src.get('nn',0):>6.2f} "
              f"{dt:>7.0f}  {'OK' if ok else 'FAIL':<6} "
              + (f"[真值{truth}] " if truth != sid else "")
              + ", ".join(f"{c[0]}={c[1]:.2f}" for c in cands))
        if not ok and len([r for r in rows if not r[3]]) <= a.detail:
            bd = est_engine.explain(sid)
            print(f"    └─ 真值 {sid} 打分: tpl={bd.get('template')} ocr={bd.get('ocr')} "
                  f"nn={bd.get('nn')} total={bd.get('total')} veto={bd.get('veto')}")
            print(f"       证据: {(bd.get('evidence') or [])[:5]}")
            top_hits = sorted(perc.templates, key=lambda h: -h.score)[:5]
            print(f"       模板命中Top5: " + ", ".join(
                f"{h.template_id.split('/',1)[1]}={h.score:.2f}" for h in top_hits))
            print(f"       OCR: {[t.text[:14] for t in perc.texts[:6]]}")

    n = len(rows)
    ok = sum(1 for r in rows if r[3])
    print("=" * 118)
    print(f"识别准确率 {ok}/{n} = {ok/n*100:.1f}%   平均单帧耗时 {t_total/n:.0f}ms "
          f"(模板 {perc_engine.report()['avg_template_ms']}ms / OCR {perc_engine.report()['avg_ocr_ms']}ms "
          f"/ NN {perc_engine.report()['avg_nn_ms']}ms)")
    fails = [(r[0], r[1], r[2]) for r in rows if not r[3]]
    if fails:
        print(f"失败界面 (界面, 真值, 估计): {fails}")
    return 0 if ok == n else 1


if __name__ == "__main__":
    raise SystemExit(main())
