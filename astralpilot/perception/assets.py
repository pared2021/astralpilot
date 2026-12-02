"""素材库：模板图片 + metadata 的统一加载与缓存。

目录规范（借鉴 StarRailCopilot 的 area/search 分离与 OneDragon 的 template_id 命名）：
    assets/templates/<namespace>/<screen_id>/<name>.png     模板小图（逻辑分辨率下裁剪）
    assets/templates/<namespace>/index.yaml                 metadata
    assets/screens/*.yaml                                   界面图（节点/边/锚点/关键词）

index.yaml 条目字段：
    template_id, screen_id, rect[x,y,w,h](逻辑), kind, label, text, threshold, search(可选，扩张像素)
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

import cv2
import numpy as np
import yaml

from astralpilot.core.config import ASSETS_DIR, resolve
from astralpilot.core.exceptions import AssetNotFoundError
from astralpilot.core.logger import get_logger
from astralpilot.core.types import LOGICAL_H, LOGICAL_W, Rect

log = get_logger("assets")


def _coerce_rect(r: Any) -> Rect | None:
    """兼容三种写法：{x,y,w,h} / [x,y,w,h] / [{x,y,w,h}, ...]（素材导出工具会产出第三种）。"""
    if r is None:
        return None
    if isinstance(r, dict) and all(k in r for k in ("x", "y", "w", "h")):
        return Rect(int(r["x"]), int(r["y"]), int(r["w"]), int(r["h"]))
    if isinstance(r, (list, tuple)):
        if len(r) == 1 and isinstance(r[0], dict):
            return _coerce_rect(r[0])
        if len(r) == 4 and all(isinstance(v, (int, float)) for v in r):
            return Rect(*[int(v) for v in r])
        if len(r) >= 1 and isinstance(r[0], dict):
            return _coerce_rect(r[0])
    return None


@dataclass
class TemplateAsset:
    template_id: str
    screen_id: str = ""
    rect: Rect | None = None  # 期望出现位置（逻辑坐标），用于加速搜索与校验
    kind: str = "icon"  # button | icon | title | text
    label: str = ""
    text: str = ""
    threshold: float = 0.82
    search_pad: int = 60  # 在期望位置周围扩张的搜索范围
    path: Path | None = None
    image: np.ndarray | None = None  # BGR，逻辑尺寸
    gray: np.ndarray | None = field(default=None, repr=False)
    mask: np.ndarray | None = None

    @property
    def size(self) -> tuple[int, int]:
        if self.image is None:
            return (0, 0)
        return int(self.image.shape[1]), int(self.image.shape[0])

    def search_rect(self) -> Rect:
        if self.rect is None:
            return Rect.full()
        return self.rect.inset(self.search_pad, self.search_pad)


@dataclass
class ScreenAsset:
    """界面图节点：一个界面由哪些锚点/关键词/可达边构成。"""

    screen_id: str
    cn_name: str = ""
    anchors: list[str] = field(default_factory=list)  # template_id 列表
    keywords: list[str] = field(default_factory=list)
    #: anchor -> 权重（命中即加分），缺省 1.0
    anchor_weights: dict[str, float] = field(default_factory=dict)
    #: 至少命中几个锚点才认定该界面
    min_anchors: int = 1
    edges: dict[str, str] = field(default_factory=dict)  # 动作名 -> 目标 screen_id
    tags: list[str] = field(default_factory=list)  # overlay | world | battle ...
    meta: dict[str, Any] = field(default_factory=dict)


class AssetStore:
    """懒加载 + 线程安全的素材仓库。"""

    def __init__(self, root: str | Path | None = None, namespaces: Iterable[str] = ("mock", "real")) -> None:
        self.root = Path(root) if root else (ASSETS_DIR / "templates")
        self.namespaces = list(namespaces)
        self._templates: dict[str, TemplateAsset] = {}
        self._screens: dict[str, ScreenAsset] = {}
        self._loaded_index = False
        self._loaded_screens = False
        self._lock = threading.RLock()

    # ------------------------------------------------------------------ #
    # index
    # ------------------------------------------------------------------ #
    def load_index(self, force: bool = False) -> int:
        with self._lock:
            if self._loaded_index and not force:
                return len(self._templates)
            self._templates.clear()
            # index.yaml 可能在 root/<ns>/ 下（多命名空间）或直接在 root 下（单文件汇总）
            candidates: list[tuple[Path, str]] = []
            shared = self.root / "index.yaml"
            if shared.exists():
                candidates.append((shared, ""))
            for ns in self.namespaces:
                idx = self.root / ns / "index.yaml"
                if idx.exists():
                    candidates.append((idx, ns))
            for idx, ns in candidates:
                with open(idx, "r", encoding="utf-8") as f:
                    data = yaml.safe_load(f) or {}
                entries = data.get("templates") if isinstance(data, dict) else data
                for e in entries or []:
                    if not isinstance(e, dict):
                        continue
                    tid = e.get("template_id", "")
                    if not ns and "/" in tid and tid.split("/", 1)[0] not in self.namespaces:
                        continue
                    t = self._parse_entry(e, ns)
                    if t is not None:
                        self._templates[t.template_id] = t
            # 目录里有图但 index 没登记的，也兜底注册（threshold 用默认值）
            indexed_paths = {t.path.resolve() for t in self._templates.values() if t.path is not None}
            for ns in self.namespaces:
                base = self.root / ns
                if not base.is_dir():
                    continue
                for png in base.rglob("*.png"):
                    if png.resolve() in indexed_paths:
                        continue
                    tid = f"{ns}/{png.relative_to(base).with_suffix('').as_posix()}"
                    if tid not in self._templates:
                        self._templates[tid] = TemplateAsset(template_id=tid, path=png)
            n_thr = self._apply_calibrated_thresholds()
            self._loaded_index = True
            log.info("素材库已加载 %d 个模板（命名空间: %s%s）", len(self._templates),
                     ",".join(self.namespaces), f"，标定阈值 {n_thr} 条" if n_thr else "")
            return len(self._templates)

    def _apply_calibrated_thresholds(self) -> int:
        """套用审计标定出的逐模板阈值（assets/templates/thresholds.yaml）。

        index.yaml 里的阈值是按 kind 拍的（icon 0.75 / text 0.68），从未经实测校准；
        于是 battle/bar_enemy_hp 会在 world 帧上以 0.798 命中，把 world 判成 battle。
        标定值由 scripts/build_screen_graph.py 的判别力审计实测生成，单独存一个文件，
        这样重新导出素材（覆盖 index.yaml）也不会丢掉标定结果。
        """
        f = self.root / "thresholds.yaml"
        if not f.exists():
            return 0
        try:
            with open(f, "r", encoding="utf-8") as fh:
                data = yaml.safe_load(fh) or {}
        except Exception as e:  # noqa: BLE001
            log.warning("标定阈值文件解析失败，已忽略: %s", e)
            return 0
        table = data.get("thresholds") if isinstance(data, dict) else data
        n = 0
        for tid, thr in (table or {}).items():
            t = self._templates.get(tid)
            if t is not None and isinstance(thr, (int, float)):
                t.threshold = float(thr)
                n += 1
        return n

    def _parse_entry(self, e: dict[str, Any], ns: str) -> TemplateAsset | None:
        tid = e.get("template_id")
        if not tid:
            return None
        rect = _coerce_rect(e.get("rect"))
        path = e.get("path")
        p = resolve(path) if path else (self.root / f"{tid}.png")
        if not p.exists():
            p2 = self.root / f"{tid}.png"
            p = p2 if p2.exists() else p
        return TemplateAsset(
            template_id=tid,
            screen_id=e.get("screen_id", ""),
            rect=rect,
            kind=e.get("kind", "icon"),
            label=e.get("label", ""),
            text=str(e.get("text", "") or ""),
            threshold=float(e.get("threshold", 0.82)),
            search_pad=int(e.get("search", 60)),
            path=p,
        )

    # ------------------------------------------------------------------ #
    # screens
    # ------------------------------------------------------------------ #
    def load_screens(self, force: bool = False) -> dict[str, ScreenAsset]:
        with self._lock:
            if self._loaded_screens and not force:
                return self._screens
            self._screens.clear()
            d = ASSETS_DIR / "screens"
            if d.is_dir():
                for f in sorted(d.glob("*.yaml")):
                    self._merge_screen_file(f)
            self._loaded_screens = True
            log.info("界面图已加载 %d 个界面", len(self._screens))
            return self._screens

    def _merge_screen_file(self, path: Path) -> None:
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        screens = data.get("screens", data) if isinstance(data, dict) else data
        if isinstance(screens, dict):
            items: Iterable[dict] = ({"screen_id": k, **(v or {})} for k, v in screens.items())
        else:
            items = screens
        for s in items or []:
            sid = s.get("screen_id")
            if not sid:
                continue
            sa = ScreenAsset(
                screen_id=sid,
                cn_name=s.get("cn_name", ""),
                anchors=list(s.get("anchors", []) or []),
                keywords=list(s.get("keywords", []) or []),
                anchor_weights=dict(s.get("anchor_weights", {}) or {}),
                min_anchors=int(s.get("min_anchors", 1)),
                edges=dict(s.get("edges", {}) or {}),
                tags=list(s.get("tags", []) or []),
                meta=dict(s.get("meta", {}) or {}),
            )
            self._screens[sid] = sa

    # ------------------------------------------------------------------ #
    # 取素材
    # ------------------------------------------------------------------ #
    def template_ids(self, screen_id: str | None = None) -> list[str]:
        self.load_index()
        if screen_id is None:
            return list(self._templates)
        return [t.template_id for t in self._templates.values() if t.screen_id == screen_id]

    def get(self, template_id: str) -> TemplateAsset:
        self.load_index()
        t = self._templates.get(template_id)
        if t is None:
            raise AssetNotFoundError(f"模板不存在: {template_id}")
        return t

    def image(self, template_id: str) -> np.ndarray:
        t = self.get(template_id)
        self.ensure_loaded(t)
        assert t.image is not None
        return t.image

    def gray(self, template_id: str) -> np.ndarray:
        t = self.get(template_id)
        self.ensure_loaded(t)
        assert t.gray is not None
        return t.gray

    def ensure_loaded(self, t: TemplateAsset) -> TemplateAsset:
        if t.image is not None:
            return t
        with self._lock:
            if t.image is not None:
                return t
            if t.path is None or not t.path.exists():
                raise AssetNotFoundError(f"模板文件缺失: {t.template_id} ({t.path})")
            img = cv2.imdecode(np.fromfile(str(t.path), dtype=np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                raise AssetNotFoundError(f"模板文件无法解码: {t.path}")
            t.image = img
            t.gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            if t.rect is None:
                h, w = img.shape[:2]
                t.rect = Rect(0, 0, min(w, LOGICAL_W), min(h, LOGICAL_H))
            mask_path = t.path.with_name(t.path.stem + "_mask.png")
            if mask_path.exists():
                m = cv2.imdecode(np.fromfile(str(mask_path), dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
                t.mask = m
        return t

    def screens(self) -> dict[str, ScreenAsset]:
        return dict(self.load_screens())

    def screen(self, screen_id: str) -> ScreenAsset | None:
        return self.load_screens().get(screen_id)

    def stats(self) -> dict[str, Any]:
        self.load_index()
        self.load_screens()
        by_ns: dict[str, int] = {}
        for tid in self._templates:
            ns = tid.split("/", 1)[0]
            by_ns[ns] = by_ns.get(ns, 0) + 1
        missing = [t.template_id for t in self._templates.values() if t.path and not t.path.exists()]
        return {
            "templates": len(self._templates),
            "screens": len(self._screens),
            "by_namespace": by_ns,
            "missing_files": missing,
            "root": str(self.root),
            "logical": f"{LOGICAL_W}x{LOGICAL_H}",
        }
