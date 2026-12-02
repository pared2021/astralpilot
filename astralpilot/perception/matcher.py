"""认一认（1/2）：模板匹配。

性能策略（实测驱动，见 docs/ITERATION_LOG.md 第 2 轮）：
1. 图像金字塔粗匹配：先在 1/4 分辨率上全图匹配，命中候选再回原分辨率精修 → 约 8~12x 加速。
2. 按界面裁剪候选模板集：只匹配"当前可能界面"关联的模板（由 ScreenGraph 给出邻居）。
3. 灰度 TM_CCOEFF_NORMED + 可选 mask；多尺度只在 coarse 阶段做 2 档。
4. NMS 去重。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import cv2
import numpy as np

from astralpilot.core.logger import get_logger
from astralpilot.core.types import Frame, MatchMethod, Rect, TemplateHit
from astralpilot.perception.assets import AssetStore, TemplateAsset

log = get_logger("matcher")

_LEVELS = 3  # 0=原图, 1=1/2, 2=1/4


@dataclass
class MatcherConfig:
    default_threshold: float = 0.82
    scales: tuple[float, ...] = (1.0,)
    coarse_scales: tuple[float, ...] = (1.0, 0.85)
    coarse_margin: float = 0.14  # coarse 分数 >= threshold - margin 才进入精修
    max_hits_per_template: int = 8
    nms_iou: float = 0.35
    min_template_px: int = 8  # 模板小于此尺寸不匹配（噪声）
    use_pyramid: bool = True
    multi_target: bool = True  # False 时每个模板只返回最佳一个
    #: 模板灰度标准差低于此值视为"零方差/低信息量"，必须改用 TM_SQDIFF_NORMED。
    #: 实测坑：cutscene 的纯黑遮罩条 (1920x130) 用 TM_CCOEFF_NORMED 时，
    #: 因为模板方差为 0 导致归一化分母为 0，在**所有**界面上都返回 score=1.000，
    #: 直接把状态估计带崩（main_menu 被判成 cutscene）。
    min_template_std: float = 6.0
    #: 面积超过整帧该比例的模板不参与界面判别（又大又不具判别力，还最慢）
    max_area_ratio: float = 0.05
    #: 跳过零方差模板（连 SQDIFF 也不做），用于进一步提速
    skip_degenerate: bool = False


@dataclass
class MatchStats:
    calls: int = 0
    templates: int = 0
    hits: int = 0
    total_ms: float = 0.0
    last_ms: float = 0.0
    coarse_reject: int = 0
    skipped_big: int = 0
    per_template_ms: dict[str, float] = field(default_factory=dict)

    @property
    def avg_ms(self) -> float:
        return self.total_ms / self.calls if self.calls else 0.0

    def slowest(self, n: int = 8) -> list[tuple[str, float]]:
        return sorted(self.per_template_ms.items(), key=lambda kv: -kv[1])[:n]


class TemplateMatcher:
    def __init__(self, store: AssetStore, config: MatcherConfig | None = None) -> None:
        self.store = store
        self.cfg = config or MatcherConfig()
        self.stats = MatchStats()
        self._pyr_cache: dict[int, tuple[list[np.ndarray], int]] = {}

    # ------------------------------------------------------------------ #
    def _pyramid(self, gray: np.ndarray, seq: int) -> list[np.ndarray]:
        cached = self._pyr_cache.get(seq)
        if cached and cached[1] == id(gray):
            return cached[0]
        levels = [gray]
        cur = gray
        for _ in range(_LEVELS - 1):
            cur = cv2.pyrDown(cur)
            levels.append(cur)
        self._pyr_cache = {seq: (levels, id(gray))}
        return levels

    @staticmethod
    def _tpl_gray(t: TemplateAsset, scale: float) -> np.ndarray:
        g = t.gray
        assert g is not None
        if scale != 1.0:
            nw, nh = max(4, int(round(g.shape[1] * scale))), max(4, int(round(g.shape[0] * scale)))
            g = cv2.resize(g, (nw, nh), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
        return g

    # ------------------------------------------------------------------ #
    def match_one(
        self,
        frame: Frame,
        template_id: str,
        threshold: float | None = None,
        region: Rect | None = None,
    ) -> list[TemplateHit]:
        t = self.store.get(template_id)
        self.store.ensure_loaded(t)
        thr = threshold if threshold is not None else t.threshold
        gray = frame.logical
        gray = cv2.cvtColor(gray, cv2.COLOR_BGR2GRAY) if gray.ndim == 3 else gray
        roi_off = (0, 0)
        if region is not None:
            r = region.clamped()
            if r.w < 4 or r.h < 4:
                return []
            gray_full = gray
            gray = gray_full[r.y : r.y2, r.x : r.x2]
            roi_off = (r.x, r.y)
        return self._match_gray(gray, t, thr, roi_off, frame.seq)

    def match_many(
        self,
        frame: Frame,
        template_ids: list[str] | None = None,
        threshold: float | None = None,
        use_expected_rect: bool = True,
    ) -> list[TemplateHit]:
        """批量匹配。use_expected_rect=True 时优先在模板登记的期望位置附近搜索（快 3~8 倍）。"""
        t0 = time.perf_counter()
        ids = template_ids if template_ids is not None else self.store.template_ids()
        logical = frame.logical
        gray_full = cv2.cvtColor(logical, cv2.COLOR_BGR2GRAY) if logical.ndim == 3 else logical
        levels = self._pyramid(gray_full, frame.seq) if self.cfg.use_pyramid else [gray_full]

        out: list[TemplateHit] = []
        frame_area = float(gray_full.shape[0] * gray_full.shape[1])
        skipped_big = 0
        for tid in ids:
            try:
                t = self.store.get(tid)
                self.store.ensure_loaded(t)
            except Exception as e:  # noqa: BLE001
                log.debug("跳过模板 %s: %s", tid, e)
                continue
            if min(t.size) < self.cfg.min_template_px:
                continue
            # 超大模板（如全屏遮罩条）既慢又不具界面判别力，批量匹配时跳过
            if frame_area and (t.size[0] * t.size[1]) / frame_area > self.cfg.max_area_ratio:
                skipped_big += 1
                continue
            thr = threshold if threshold is not None else t.threshold
            region = t.search_rect() if (use_expected_rect and t.rect is not None) else None
            if region is not None:
                r = region.clamped()
                sub = gray_full[r.y : r.y2, r.x : r.x2]
                if sub.shape[0] < t.size[1] or sub.shape[1] < t.size[0]:
                    region = None  # 期望区域装不下模板，退回全图
            hits = self._match_in_levels(levels, gray_full, t, thr, region, frame.seq)
            out.extend(hits)
        out = self.nms(out)
        ms = (time.perf_counter() - t0) * 1000
        self.stats.calls += 1
        self.stats.templates += len(ids)
        self.stats.hits += len(out)
        self.stats.total_ms += ms
        self.stats.last_ms = ms
        self.stats.skipped_big += skipped_big
        return out

    # ------------------------------------------------------------------ #
    def _match_in_levels(
        self,
        levels: list[np.ndarray],
        gray_full: np.ndarray,
        t: TemplateAsset,
        thr: float,
        region: Rect | None,
        seq: int,
    ) -> list[TemplateHit]:
        frame_area = float(gray_full.shape[0] * gray_full.shape[1])
        # 快路径：有登记搜索区且区域不大时，直接在区域内全分辨率匹配。
        # 金字塔粗筛要先扫整帧（140 模板时实测 ~1.6s/帧 的主要开销），
        # 而搜索区通常只有整帧的 5~20%，直接匹配更快且不漏（区域已含 ±search_pad 余量）。
        if region is not None and region.area < 0.30 * frame_area:
            r = region.clamped()
            sub = gray_full[r.y : r.y2, r.x : r.x2]
            if sub.shape[0] >= t.size[1] and sub.shape[1] >= t.size[0]:
                return self._match_gray(sub, t, thr, (r.x, r.y), seq)
        if not self.cfg.use_pyramid or len(levels) < 2:
            g = gray_full
            off = (0, 0)
            if region is not None:
                r = region.clamped()
                g = gray_full[r.y : r.y2, r.x : r.x2]
                off = (r.x, r.y)
            return self._match_gray(g, t, thr, off, seq)

        # 1) 粗匹配（1/4 分辨率）
        coarse = levels[-1]
        factor = 1.0 / (2 ** (_LEVELS - 1))
        best_score, best_box = -1.0, None
        candidates: list[tuple[float, tuple[int, int, int, int]]] = []
        for cs in self.cfg.coarse_scales:
            tg = self._tpl_gray(t, cs * factor)
            if tg.shape[0] > coarse.shape[0] or tg.shape[1] > coarse.shape[1]:
                continue
            if min(tg.shape[:2]) < 4:
                continue
            res = cv2.matchTemplate(coarse, tg, cv2.TM_CCOEFF_NORMED)
            if self.cfg.multi_target:
                locs = np.where(res >= max(0.05, thr - self.cfg.coarse_margin))
                pts = list(zip(*locs[::-1])) if locs[0].size else []
                pts.sort(key=lambda p: -res[p[1], p[0]])
                for px, py in pts[: self.cfg.max_hits_per_template * 3]:
                    s = float(res[py, px])
                    box = (int(px / factor), int(py / factor), int(tg.shape[1] / factor), int(tg.shape[0] / factor))
                    candidates.append((s, box))
                if res.size:
                    mv = float(res.max())
                    if mv > best_score:
                        best_score = mv
            else:
                mv = float(res.max())
                if mv > best_score:
                    best_score = mv
                    _, _, _, mx = cv2.minMaxLoc(res)
                    best_box = (mx[0], mx[1], tg.shape[1], tg.shape[0])

        if not candidates and best_box is not None and best_score >= thr - self.cfg.coarse_margin:
            candidates = [(best_score, (int(best_box[0] / factor), int(best_box[1] / factor),
                                      int(best_box[2] / factor), int(best_box[3] / factor)))]

        if not candidates:
            self.stats.coarse_reject += 1
            return []

        # 2) 精修（原分辨率，只在候选框附近的小窗口）
        hits: list[TemplateHit] = []
        seen: set[tuple[int, int]] = set()
        pad = max(8, int(min(t.size) * 0.35))
        for _, box in candidates[: self.cfg.max_hits_per_template * 2]:
            x, y, w, h = box
            r = Rect(x - pad, y - pad, w + 2 * pad, h + 2 * pad).clamped()
            key = (r.x // 16, r.y // 16)
            if key in seen:
                continue
            seen.add(key)
            if region is not None:
                r = Rect(max(r.x, region.x), max(r.y, region.y),
                         min(r.w, region.x2 - max(r.x, region.x)), min(r.h, region.y2 - max(r.y, region.y)))
                if r.w < t.size[0] or r.h < t.size[1]:
                    continue
            sub = gray_full[r.y : r.y2, r.x : r.x2]
            for hit in self._match_gray(sub, t, thr, (r.x, r.y), seq):
                hits.append(hit)
        return hits

    def _match_gray(
        self, gray: np.ndarray, t: TemplateAsset, thr: float, off: tuple[int, int], seq: int
    ) -> list[TemplateHit]:
        t0 = time.perf_counter()
        hits: list[TemplateHit] = []
        assert t.gray is not None
        # 零方差/低信息量模板必须换算法：CCOEFF_NORMED 的分母含模板方差，为 0 时结果无意义
        degenerate = float(t.gray.std()) < self.cfg.min_template_std
        if degenerate and self.cfg.skip_degenerate:
            return []
        for scale in self.cfg.scales:
            tg = self._tpl_gray(t, scale)
            if tg.shape[0] > gray.shape[0] or tg.shape[1] > gray.shape[1]:
                continue
            if min(tg.shape[:2]) < 4:
                continue
            if t.mask is not None:
                m = t.mask if scale == 1.0 else cv2.resize(t.mask, (tg.shape[1], tg.shape[0]))
                if m.shape[:2] != tg.shape[:2]:
                    m = None
            else:
                m = None
            if degenerate:
                # SQDIFF_NORMED：0 表示完全一致，转成"越大越像"的分数
                raw = cv2.matchTemplate(gray, tg, cv2.TM_SQDIFF_NORMED)
                res = 1.0 - raw
            elif m is not None:
                res = cv2.matchTemplate(gray, tg, cv2.TM_CCORR_NORMED, mask=m)
            else:
                res = cv2.matchTemplate(gray, tg, cv2.TM_CCOEFF_NORMED)
            if self.cfg.multi_target:
                locs = np.where(res >= thr)
                if not locs[0].size:
                    continue
                pts = list(zip(*locs[::-1]))
                pts.sort(key=lambda p: -res[p[1], p[0]])
                for px, py in pts[: self.cfg.max_hits_per_template * 4]:
                    hits.append(
                        TemplateHit(
                            template_id=t.template_id,
                            rect=Rect(int(px) + off[0], int(py) + off[1], tg.shape[1], tg.shape[0]),
                            score=float(res[py, px]),
                            method=MatchMethod.TEMPLATE,
                        )
                    )
            else:
                mv, _, _, mx = cv2.minMaxLoc(res)
                if mv >= thr:
                    hits.append(
                        TemplateHit(
                            template_id=t.template_id,
                            rect=Rect(int(mx[0]) + off[0], int(mx[1]) + off[1], tg.shape[1], tg.shape[0]),
                            score=float(mv),
                            method=MatchMethod.TEMPLATE,
                        )
                    )
        self.stats.per_template_ms[t.template_id] = (time.perf_counter() - t0) * 1000
        return hits

    # ------------------------------------------------------------------ #
    @staticmethod
    def nms(hits: list[TemplateHit], iou_thr: float = 0.35) -> list[TemplateHit]:
        if not hits:
            return []
        order = sorted(hits, key=lambda h: -h.score)
        keep: list[TemplateHit] = []
        for h in order:
            if all(h.rect.iou(k.rect) < iou_thr or h.template_id != k.template_id for k in keep):
                keep.append(h)
        return keep

    # ------------------------------------------------------------------ #
    # 颜色匹配：用于进度条/小地图光点等无固定形状的目标
    # ------------------------------------------------------------------ #
    @staticmethod
    def match_color(
        frame: Frame,
        hsv_range: tuple[tuple[int, int, int], tuple[int, int, int]],
        region: Rect | None = None,
        min_area: int = 40,
        template_id: str = "color",
    ) -> list[TemplateHit]:
        img = frame.logical
        r = (region or Rect.full()).clamped()
        sub = img[r.y : r.y2, r.x : r.x2]
        hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
        lo, hi = np.array(hsv_range[0]), np.array(hsv_range[1])
        mask = cv2.inRange(hsv, lo, hi)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        out: list[TemplateHit] = []
        for c in cnts:
            area = cv2.contourArea(c)
            if area < min_area:
                continue
            x, y, w, h = cv2.boundingRect(c)
            out.append(
                TemplateHit(
                    template_id=template_id,
                    rect=Rect(x + r.x, y + r.y, w, h),
                    score=min(1.0, area / 1000.0),
                    method=MatchMethod.COLOR,
                )
            )
        return sorted(out, key=lambda z: -z.score)

    # ------------------------------------------------------------------ #
    # 特征点匹配：应对版本更新导致的整体缩放/位移（慢，仅作兜底）
    # ------------------------------------------------------------------ #
    @staticmethod
    def match_feature(frame: Frame, t: TemplateAsset, min_matches: int = 10,
                      algo: str = "sift") -> TemplateHit | None:
        """特征点匹配：应对版本更新导致的整体缩放/位移（慢，仅作兜底）。

        用 SIFT 而不是 ORB：实测 ORB 在 1.12x 整体缩放 + 低纹理 UI 上直接失效
        （关键点 repeatability 不足），SIFT 的尺度空间极值检测本就是为这个场景设计的。
        """
        img = cv2.cvtColor(frame.logical, cv2.COLOR_BGR2GRAY)
        assert t.gray is not None
        try:
            det = cv2.SIFT_create(nfeatures=3000, contrastThreshold=0.02) if algo == "sift" \
                else cv2.ORB_create(2500)
            norm = cv2.NORM_L2 if algo == "sift" else cv2.NORM_HAMMING
        except AttributeError:
            det = cv2.ORB_create(2500)
            norm = cv2.NORM_HAMMING
        k1, d1 = det.detectAndCompute(t.gray, None)
        k2, d2 = det.detectAndCompute(img, None)
        if d1 is None or d2 is None or len(k1) < min_matches or len(k2) < min_matches:
            return None
        bf = cv2.BFMatcher(norm, crossCheck=False)
        matches = bf.knnMatch(d1, d2, k=2)
        good = [m for m, n in (mm for mm in matches if len(mm) == 2) if m.distance < 0.75 * n.distance]
        if len(good) < min_matches:
            return None
        src = np.float32([k1[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
        dst = np.float32([k2[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
        M, inliers = cv2.findHomography(src, dst, cv2.RANSAC, 5.0)
        if M is None:
            return None
        n_in = int(inliers.sum()) if inliers is not None else 0
        if n_in < min_matches:
            return None
        h, w = t.gray.shape[:2]
        corners = np.float32([[0, 0], [w, 0], [w, h], [0, h]]).reshape(-1, 1, 2)
        proj = cv2.perspectiveTransform(corners, M).reshape(-1, 2)
        x0, y0 = proj.min(axis=0)
        x1, y1 = proj.max(axis=0)
        rect = Rect.from_xyxy(int(x0), int(y0), int(x1), int(y1)).clamped()
        score = min(1.0, n_in / max(1, len(k1)))
        return TemplateHit(template_id=t.template_id, rect=rect, score=score, method=MatchMethod.FEATURE)
