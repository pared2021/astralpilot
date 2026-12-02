"""认一认的编排器：按预算调度 模板匹配 / OCR / 神经网络 三路识别。

预算策略（实测数据见 docs/ITERATION_LOG.md）：
- 神经网络每帧都跑（CUDA P50 ≈ 8ms）——它最便宜且能泛化；
- 模板匹配每帧跑，但只在"当前可能界面 + 叠加层"的模板子集上跑；
- OCR 最贵（CPU 30~120ms），只在三种情况触发：
  ① 当前界面登记了 ocr_regions；② 模板与 NN 结论分歧；③ 距上次 OCR 已超过 cache 有效期且任务显式要求。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

import numpy as np

from astralpilot.cognition.screens import UNKNOWN as UNKNOWN_SCREEN
from astralpilot.cognition.screens import ScreenGraph
from astralpilot.core.logger import get_logger
from astralpilot.core.types import Frame, NnPrediction, Perception, Rect
from astralpilot.perception.assets import AssetStore
from astralpilot.perception.matcher import MatcherConfig, TemplateMatcher
from astralpilot.perception.ocr import OcrConfig, OcrEngine
from astralpilot.perception.uinet.infer import InferConfig, UiNetPredictor

log = get_logger("perception")


@dataclass
class PerceptionConfig:
    enable_template: bool = True
    enable_ocr: bool = True
    enable_nn: bool = True
    #: 模板候选集在界面图上向外扩张几跳
    neighbor_expand: int = 1
    #: 分歧判定阈值：NN top1 与模板最佳界面不一致时触发 OCR 复核
    disagreement_check: bool = True
    #: 每 N 帧强制整屏 OCR 一次（兜底，防止漏掉文本线索）
    force_ocr_every: int = 25
    ocr_regions_default: list[Rect] = field(default_factory=list)
    frame_hash_for_cache: bool = True


class PerceptionEngine:
    def __init__(
        self,
        store: AssetStore,
        graph: ScreenGraph,
        matcher: TemplateMatcher | None = None,
        ocr: OcrEngine | None = None,
        nn: UiNetPredictor | None = None,
        config: PerceptionConfig | None = None,
    ) -> None:
        self.store = store
        self.graph = graph
        self.matcher = matcher or TemplateMatcher(store, MatcherConfig())
        self.ocr = ocr or OcrEngine(OcrConfig())
        self.nn = nn or UiNetPredictor(InferConfig())
        self.cfg = config or PerceptionConfig()
        self._frame_count = 0
        self._last_gray: np.ndarray | None = None
        self._last_hash: int = 0
        self._prev_unknown = False
        self.stats: dict[str, Any] = {
            "frames": 0, "template_ms": 0.0, "ocr_ms": 0.0, "nn_ms": 0.0, "total_ms": 0.0,
            "ocr_runs": 0, "ocr_full_runs": 0, "nn_ready": None, "template_ids": 0, "hits": 0,
            "texts": 0,
        }

    # ------------------------------------------------------------------ #
    @staticmethod
    def _gray_hash(img: np.ndarray) -> int:
        g = img[::16, ::16] if img.shape[0] > 64 else img
        if g.ndim == 3:
            g = g.mean(axis=2)
        return int(np.round(g, 0).astype(np.uint8).tobytes().__hash__())

    def frame_changed(self, frame: Frame, threshold: float = 0.995) -> tuple[bool, float]:
        """画面是否发生变化（卡死检测用）。返回 (changed, similarity)。"""
        import cv2

        g = cv2.cvtColor(frame.logical, cv2.COLOR_BGR2GRAY)
        g = cv2.resize(g, (240, 135))
        if self._last_gray is None:
            self._last_gray = g
            return True, 0.0
        sim = 1.0 - float(np.abs(g.astype(np.int16) - self._last_gray.astype(np.int16)).mean()) / 255.0
        self._last_gray = g
        return sim < threshold, sim

    # ------------------------------------------------------------------ #
    def perceive(
        self,
        frame: Frame,
        hint: Iterable[str] | None = None,
        need_ocr: bool = False,
        ocr_regions: Sequence[Rect] | None = None,
    ) -> Perception:
        t_all = time.perf_counter()
        self._frame_count += 1
        perc = Perception(frame=frame)

        # --- 神经网络（最便宜、最先跑，其结论用于收窄模板候选集）--- #
        nn_pred: NnPrediction | None = None
        if self.cfg.enable_nn:
            t0 = time.perf_counter()
            try:
                nn_pred = self.nn.predict(frame.logical, with_ood=True)
                if nn_pred.labels:
                    perc.nn = nn_pred
            except Exception as e:  # noqa: BLE001
                log.debug("神经网络推理跳过: %s", e)
            perc.elapsed_ms["nn"] = (time.perf_counter() - t0) * 1000

        # --- 模板匹配：候选集 = 上一帧界面邻域 ∪ 叠加层 --- #
        # 不把 NN 标签并入候选集：NN 自信猜错时会把错误界面的模板注入候选，
        # 这些模板误命中后又与 NN 互证，形成自我确认的错误（实测 --nn 0/4 的根因）。
        if self.cfg.enable_template:
            t0 = time.perf_counter()
            hints = {h for h in (hint or ()) if h and h != UNKNOWN_SCREEN}
            ids: list[str] = []
            if hints:
                expand = self.cfg.neighbor_expand + (2 if self._prev_unknown else 0)
                ids = self.graph.candidate_templates(hints, expand=expand)
            if not ids:
                # 关键兜底：候选集为空时必须回到全库。
                # 否则一旦被判为 unknown（该节点无锚点也无邻居），候选集恒为空，
                # 之后永远认不出任何界面——这是实测未知率 72% 的死锁根因。
                ids = self.store.template_ids()
            perc.templates = self.matcher.match_many(frame, ids or None)
            perc.elapsed_ms["template"] = (time.perf_counter() - t0) * 1000
            self.stats["template_ids"] = len(ids)

        # --- OCR：按预算触发 --- #
        # 整屏 OCR 实测 1000ms+，ROI OCR 只有几十毫秒，所以：
        # 有登记 ROI 的界面每帧跑 ROI；整屏 OCR 只做低频兜底与分歧仲裁。
        do_ocr = False
        full_screen_ocr = False
        regions: list[Rect] = [] if need_ocr else list(ocr_regions or [])
        needs_roi = False
        if self.cfg.enable_ocr and self.ocr.cfg.enabled:
            if not regions and hint:
                seen_regions: set[tuple[int, int, int, int]] = set()
                for sid in hint:
                    node = self.graph.get(sid)
                    if node is None:
                        continue
                    if node.needs_ocr:
                        needs_roi = True
                    for r in node.ocr_regions:
                        k = r.as_tuple()
                        if k not in seen_regions and len(seen_regions) < 3:
                            seen_regions.add(k)
                            regions.append(r)
            ambiguous = False
            if perc.templates:
                top = perc.templates[0].score
                ambiguous = top < 0.9
            if need_ocr:
                # 复核一律整屏：调用方的"当前界面"估计本身可能错误，
                # 沿用其 ROI 会读到空白区域，互斥词永远不触发（实测 assign→unknown 的根因）
                full_screen_ocr = True
                regions = []
                do_ocr = True
            elif regions and needs_roi:
                do_ocr = True
            elif ambiguous or (self._frame_count % max(1, self.cfg.force_ocr_every) == 0):
                full_screen_ocr = True
                do_ocr = True
        if do_ocr:
            t0 = time.perf_counter()
            perc.texts = self.ocr.recognize(
                frame, None if full_screen_ocr else (regions or None), force=need_ocr,
            )
            perc.elapsed_ms["ocr"] = (time.perf_counter() - t0) * 1000
            perc.elapsed_ms["ocr_full"] = 1.0 if full_screen_ocr else 0.0
            self.stats["ocr_runs"] += 1
            self.stats["ocr_full_runs"] += int(full_screen_ocr)

        perc.elapsed_ms["total"] = (time.perf_counter() - t_all) * 1000
        self.stats["frames"] += 1
        self.stats["template_ms"] += perc.elapsed_ms.get("template", 0.0)
        self.stats["ocr_ms"] += perc.elapsed_ms.get("ocr", 0.0)
        self.stats["nn_ms"] += perc.elapsed_ms.get("nn", 0.0)
        self.stats["total_ms"] += perc.elapsed_ms["total"]
        self.stats["hits"] += len(perc.templates)
        self.stats["texts"] += len(perc.texts)
        self.stats["nn_ready"] = self.nn.ready if self.stats["nn_ready"] is None else self.stats["nn_ready"]
        return perc

    def set_prev_unknown(self, unknown: bool) -> None:
        """由引擎在每步结束时回写：上一步是否认不出界面（决定下一步的搜索半径）。"""
        self._prev_unknown = bool(unknown)

    # ------------------------------------------------------------------ #
    @property
    def avg_total_ms(self) -> float:
        return self.stats["total_ms"] / self.stats["frames"] if self.stats["frames"] else 0.0

    def report(self) -> dict[str, Any]:
        n = max(1, self.stats["frames"])
        return {
            "frames": self.stats["frames"],
            "avg_total_ms": round(self.avg_total_ms, 2),
            "avg_template_ms": round(self.stats["template_ms"] / n, 2),
            "avg_ocr_ms": round(self.stats["ocr_ms"] / n, 2),
            "avg_nn_ms": round(self.stats["nn_ms"] / n, 2),
            "ocr_runs": self.stats["ocr_runs"],
            "ocr_full_runs": self.stats["ocr_full_runs"],
            "ocr_rate": round(self.stats["ocr_runs"] / n, 3),
            "avg_template_candidates": round(self.stats["template_ids"] / n, 1),
            "avg_hits": round(self.stats["hits"] / n, 2),
            "nn_ready": self.stats["nn_ready"],
            "nn_avg_ms": round(self.nn.avg_ms, 2),
            "matcher_avg_ms": round(self.matcher.stats.avg_ms, 2),
        }
