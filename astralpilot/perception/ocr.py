"""认一认（2/2）：OCR 封装（RapidOCR / ONNX，Apache-2.0）。

工程约束（来自调研：March7thAssistant 因每帧跑 OCR 导致内存泄漏与卡顿）：
- 同一帧最多跑一次，结果按 frame.key 缓存；
- 跨帧调度由 PerceptionEngine 控制，不能因限频跳过新帧/新 ROI 的排斥证据；
- 优先只在指定 ROI 上跑，整屏 OCR 是最后手段；
- 结果坐标统一转换到 1920x1080 逻辑空间。
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Sequence

import cv2
import numpy as np

from astralpilot.core.logger import get_logger
from astralpilot.core.types import Frame, OcrHit, Rect

log = get_logger("ocr")


@dataclass
class OcrConfig:
    enabled: bool = True
    engine: str = "rapidocr"
    #: 保留旧配置兼容；新帧/新 ROI 不再因此跳过 OCR。
    min_interval: float = 0.35
    cache_seconds: float = 0.5
    min_score: float = 0.6
    regions: list[Rect] = field(default_factory=list)
    #: 预处理：游戏 UI 多为亮字暗底，二值化能显著提升召回
    preprocess: str = "auto"  # none | auto | binarize
    max_side: int = 1920


@dataclass
class OcrStats:
    calls: int = 0
    cache_hits: int = 0
    skipped: int = 0
    total_ms: float = 0.0
    last_ms: float = 0.0
    texts: int = 0

    @property
    def avg_ms(self) -> float:
        return self.total_ms / self.calls if self.calls else 0.0


class OcrEngine:
    """惰性初始化的 OCR。首次调用才加载模型（约 1~2s），避免拖慢启动。"""

    def __init__(self, config: OcrConfig | None = None) -> None:
        self.cfg = config or OcrConfig()
        self._impl: Any = None
        self._init_error: str = ""
        self._lock = threading.RLock()
        self._cache: dict[str, tuple[float, list[OcrHit]]] = {}
        self._last_run = 0.0
        self.stats = OcrStats()

    # ------------------------------------------------------------------ #
    @property
    def available(self) -> bool:
        return self._ensure() is not None

    def _ensure(self) -> Any:
        if self._impl is not None:
            return self._impl
        with self._lock:
            if self._impl is not None:
                return self._impl
            if self._init_error:
                return None
            try:
                from rapidocr_onnxruntime import RapidOCR  # type: ignore

                self._impl = RapidOCR()
                log.info("RapidOCR 初始化完成")
            except Exception as e:  # noqa: BLE001
                try:
                    from rapidocr import RapidOCR  # type: ignore

                    self._impl = RapidOCR()
                    log.info("RapidOCR(3.x) 初始化完成")
                except Exception as e2:  # noqa: BLE001
                    self._init_error = f"{type(e).__name__}: {e} / {type(e2).__name__}: {e2}"
                    log.warning("OCR 不可用，将只用模板匹配与神经网络: %s", self._init_error)
                    return None
        return self._impl

    # ------------------------------------------------------------------ #
    @staticmethod
    def _preprocess(img: np.ndarray, mode: str) -> np.ndarray:
        if mode == "none":
            return img
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
        if mode == "binarize":
            return cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
        # auto: CLAHE 提对比度，暗底亮字更稳
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        return clahe.apply(gray)

    def _run_raw(self, img: np.ndarray) -> list[tuple[np.ndarray, str, float]]:
        impl = self._ensure()
        if impl is None:
            return []
        res = impl(img)
        # 兼容 (result, elapse) / (result, elapse_list) / result 三种返回
        data = res[0] if isinstance(res, tuple) else res
        if not data:
            return []
        out: list[tuple[np.ndarray, str, float]] = []
        for item in data:
            try:
                box, text, score = item[0], item[1], float(item[2])
            except Exception:  # noqa: BLE001
                continue
            out.append((np.asarray(box, dtype=np.float32), str(text), score))
        return out

    # ------------------------------------------------------------------ #
    def recognize(
        self,
        frame: Frame,
        regions: Sequence[Rect] | None = None,
        force: bool = False,
        preprocess: str | None = None,
    ) -> list[OcrHit]:
        """识别一帧中的文本，返回逻辑坐标 OcrHit 列表。"""
        if not self.cfg.enabled:
            return []
        regs = list(regions) if regions else list(self.cfg.regions)
        ckey = f"{frame.key}|{len(regs)}|{'-'.join(str(r.as_tuple()) for r in regs)}|{preprocess or self.cfg.preprocess}"

        now = time.perf_counter()
        if not force:
            hit = self._cache.get(ckey)
            if hit and (now - hit[0]) < self.cfg.cache_seconds:
                self.stats.cache_hits += 1
                return list(hit[1])

        t0 = time.perf_counter()
        logical = frame.logical
        sx = 1.0
        if max(logical.shape[:2]) > self.cfg.max_side:
            sx = self.cfg.max_side / max(logical.shape[:2])
        out: list[OcrHit] = []
        try:
            if not regs:
                img = logical
                img = cv2.resize(img, None, fx=sx, fy=sx) if sx != 1.0 else img
                img = self._preprocess(img, preprocess or self.cfg.preprocess)
                for box, text, score in self._run_raw(img):
                    out.append(self._to_hit(box, text, score, 0, 0, sx))
            else:
                for r in regs:
                    rc = r.clamped()
                    sub = logical[rc.y : rc.y2, rc.x : rc.x2]
                    if sub.size == 0 or min(sub.shape[:2]) < 12:
                        continue
                    ssx = sx
                    img = cv2.resize(sub, None, fx=ssx, fy=ssx) if ssx != 1.0 else sub
                    img = self._preprocess(img, preprocess or self.cfg.preprocess)
                    for box, text, score in self._run_raw(img):
                        out.append(self._to_hit(box, text, score, rc.x, rc.y, ssx))
        except Exception as e:  # noqa: BLE001
            log.warning("OCR 运行失败: %s", e)
            return []

        out = [h for h in out if h.score >= self.cfg.min_score and h.text.strip()]
        out = self._merge_duplicates(out)
        ms = (time.perf_counter() - t0) * 1000
        self._last_run = time.perf_counter()
        self.stats.calls += 1
        self.stats.total_ms += ms
        self.stats.last_ms = ms
        self.stats.texts += len(out)
        self._cache[ckey] = (time.perf_counter(), list(out))
        if len(self._cache) > 32:
            for k in list(self._cache)[: len(self._cache) - 32]:
                self._cache.pop(k, None)
        return out

    def _to_hit(self, box: np.ndarray, text: str, score: float, ox: int, oy: int, scale: float) -> OcrHit:
        pts = box.reshape(-1, 2) / max(scale, 1e-6)
        x0, y0 = pts.min(axis=0)
        x1, y1 = pts.max(axis=0)
        rect = Rect(int(x0) + ox, int(y0) + oy, max(1, int(x1 - x0)), max(1, int(y1 - y0))).clamped()
        return OcrHit(text=text.strip(), rect=rect, score=score)

    @staticmethod
    def _merge_duplicates(hits: list[OcrHit]) -> list[OcrHit]:
        """ROI 重叠时同一文本可能被识别多次，按 IoU + 文本相同去重。"""
        out: list[OcrHit] = []
        for h in sorted(hits, key=lambda z: -z.score):
            dup = False
            for k in out:
                if k.text == h.text and k.rect.iou(h.rect) > 0.3:
                    dup = True
                    break
            if not dup:
                out.append(h)
        return out

    # ------------------------------------------------------------------ #
    def find_text(self, frame: Frame, keyword: str, regions: Sequence[Rect] | None = None) -> OcrHit | None:
        for h in self.recognize(frame, regions):
            if keyword in h.text:
                return h
        return None

    def read_number(self, frame: Frame, region: Rect, default: int | None = None) -> int | None:
        """读取 ROI 里的第一个整数（体力、活跃度、章节号等）。"""
        import re

        for h in self.recognize(frame, [region]):
            m = re.search(r"-?\d+", h.text.replace(",", ""))
            if m:
                return int(m.group())
        return default
