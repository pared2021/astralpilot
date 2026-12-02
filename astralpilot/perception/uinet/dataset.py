"""数据集：从 mockgame 导出的 images/ + labels.csv 构建训练/验证集。

增强策略（游戏 UI 有方向语义）：
- **允许**：亮度/对比度/gamma、高斯噪声、轻模糊、JPEG 压缩伪影、随机缩放裁剪、色偏、局部遮挡(模拟弹窗)
- **禁止**：水平翻转、大角度旋转（会破坏"左上小地图/右上按钮"的空间语义）
"""

from __future__ import annotations

import csv
import hashlib
import random
import zlib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

import cv2
import numpy as np
import torch
from torch.utils.data import Dataset

from astralpilot.perception.image_hash import perceptual_hash
from astralpilot.perception.uinet.model import IMAGENET_MEAN, IMAGENET_STD, INPUT_H, INPUT_W


@dataclass
class AugConfig:
    brightness: float = 0.22
    contrast: float = 0.22
    gamma_range: tuple[float, float] = (0.8, 1.25)
    noise_sigma: float = 6.0
    blur_prob: float = 0.15
    jpeg_prob: float = 0.30
    jpeg_range: tuple[int, int] = (55, 92)
    shift_px: int = 10  # 模拟 UI 整体位移/分辨率差异
    scale_range: tuple[float, float] = (0.97, 1.04)
    hue_shift: float = 6.0
    occlude_prob: float = 0.10  # 随机矩形遮挡，模拟意外弹窗
    mixup_prob: float = 0.0


@dataclass
class DatasetStats:
    total: int = 0
    train: int = 0
    val: int = 0
    num_labels: int = 0
    per_label: dict[str, int] = field(default_factory=dict)
    per_label_val: dict[str, int] = field(default_factory=dict)
    multi_label_frames: int = 0
    labels: list[str] = field(default_factory=list)
    source_dirs: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "total": self.total,
            "train": self.train,
            "val": self.val,
            "num_labels": self.num_labels,
            "labels": self.labels,
            "multi_label_frames": self.multi_label_frames,
            "per_label": self.per_label,
            "per_label_val": self.per_label_val,
            "source_dirs": self.source_dirs,
        }


def read_labels_csv(path: Path) -> list[dict[str, str]]:
    with open(path, "r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def collect_sources(roots: Sequence[str | Path]) -> list[tuple[Path, list[dict[str, str]]]]:
    """支持多个数据源目录合并（合成数据 + 真实采集数据）。"""
    out: list[tuple[Path, list[dict[str, str]]]] = []
    for r in roots:
        root = Path(r)
        if not root.exists():
            continue
        csvp = root / "labels.csv"
        if not csvp.exists():
            cands = list(root.glob("*labels*.csv"))
            if not cands:
                continue
            csvp = cands[0]
        rows = read_labels_csv(csvp)
        if rows:
            out.append((root, rows))
    return out


_IMAGE_HASH_CACHE: dict[tuple[str, int, int], tuple[str, int | None]] = {}


def _image_hashes(path: Path) -> tuple[str, int | None]:
    stat = path.stat()
    key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size)
    if key not in _IMAGE_HASH_CACHE:
        data = path.read_bytes()
        image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        _IMAGE_HASH_CACHE[key] = (
            hashlib.sha256(data).hexdigest(),
            perceptual_hash(image),
        )
    return _IMAGE_HASH_CACHE[key]


def _select_validation_groups(
    rows: Sequence[tuple[Path, list[int], str]],
    groups: dict[int, list[int]],
    labels: Sequence[str],
    *,
    val_ratio: float,
    seed: int,
) -> set[int]:
    label_totals: Counter[int] = Counter()
    group_counts: dict[int, Counter[int]] = {}
    groups_by_label: dict[int, list[int]] = {}
    for root, indices in groups.items():
        counts = Counter(label for index in indices for label in rows[index][1])
        group_counts[root] = counts
        for label, count in counts.items():
            label_totals[label] += count
            groups_by_label.setdefault(label, []).append(root)

    def group_key(root: int) -> tuple[int, int]:
        names = "|".join(sorted(rows[index][0].name for index in groups[root]))
        return len(groups[root]), zlib.crc32(f"{names}:{seed}".encode())

    val_roots: set[int] = set()
    val_counts: Counter[int] = Counter()
    for label in sorted(range(len(labels)), key=lambda index: labels[index]):
        target = max(1, int(round(label_totals[label] * val_ratio)))
        for root in sorted(groups_by_label.get(label, []), key=group_key):
            if val_counts[label] >= target:
                break
            if root in val_roots:
                continue
            additions = group_counts[root]
            if any(val_counts[name] + count >= label_totals[name]
                   for name, count in additions.items()):
                continue
            val_roots.add(root)
            val_counts.update(additions)

    while True:
        val_counts = Counter(
            label
            for root in val_roots
            for index in groups[root]
            for label in rows[index][1]
        )
        missing = {
            label for label, total in label_totals.items()
            if total > 0 and val_counts[label] >= total
        }
        removable = [root for root in val_roots if set(group_counts[root]) & missing]
        if not removable:
            break
        val_roots.remove(max(removable, key=group_key))
    return {index for root in val_roots for index in groups[root]}


class UiDataset(Dataset):
    """返回 (tensor CHW float32 normalized, target L float32, idx_tensor L int64)。

    划分策略：按全部标签分层，在 SHA-256/pHash 去重组层面抽取验证集，
    避免精确或近似重复画面跨集合泄漏；优先覆盖副标签，且不把整类训练样本清空。
    不使用导出文件里的 split 列——实测 mockgame 的导出把 split 按"类别块"写入
    （验证集只含 stamina_farm/story_complete/unknown 三类，训练集里后两类为 0 张），
    导致模型从没见过 unknown、验证指标也完全失真（val acc 0.29 的真正根因）。
    """

    def __init__(
        self,
        roots: Sequence[str | Path],
        labels: Sequence[str],
        split: str = "train",
        aug: AugConfig | None = None,
        val_ratio: float = 0.12,
        seed: int = 0,
        h: int = INPUT_H,
        w: int = INPUT_W,
        use_export_split: bool = False,
        near_dup_threshold: int = 5,
    ) -> None:
        if not 0 <= near_dup_threshold <= 64:
            raise ValueError("near_dup_threshold 必须在 0..64 之间")
        self.labels = list(labels)
        self.label_index = {label: i for i, label in enumerate(self.labels)}
        self.split = split
        self.aug = aug or AugConfig()
        self.h, self.w = h, w
        self.rng = random.Random(seed)
        self.nprng = np.random.RandomState(seed)
        self.items: list[tuple[Path, list[int]]] = []

        sources = collect_sources(roots)
        all_rows: list[tuple[Path, list[int], str]] = []
        hashed: set[str] = set()
        for root, rows in sources:
            for row in rows:
                fn = row.get("filename") or row.get("file") or ""
                if not fn:
                    continue
                p = root / "images" / fn
                if not p.exists():
                    p = root / fn
                if not p.exists():
                    continue
                raw = row.get("labels") or row.get("label") or row.get("screen_id") or ""
                names = [x.strip() for x in str(raw).replace("|", ";").split(";") if x.strip()]
                if not names and row.get("screen_id"):
                    names = [row["screen_id"].strip()]
                idxs = sorted({self.label_index[n] for n in names if n in self.label_index})
                if not idxs:
                    continue
                key = f"{p.resolve()}|{','.join(map(str, idxs))}"
                if key in hashed:
                    continue
                hashed.add(key)
                all_rows.append((p, idxs, str(row.get("screen_id") or names[0])))

        if not use_export_split:
            parent = list(range(len(all_rows)))

            def find(index: int) -> int:
                while parent[index] != index:
                    parent[index] = parent[parent[index]]
                    index = parent[index]
                return index

            def union(left: int, right: int) -> None:
                left_root, right_root = find(left), find(right)
                if left_root != right_root:
                    parent[right_root] = left_root

            exact_groups: dict[str, int] = {}
            perceptual_groups: list[tuple[int, int]] = []
            for index, (path, _idxs, _primary) in enumerate(all_rows):
                content_digest, image_digest = _image_hashes(path)
                if content_digest in exact_groups:
                    union(index, exact_groups[content_digest])
                else:
                    exact_groups[content_digest] = index
                if image_digest is not None:
                    perceptual_groups.append((image_digest, index))

            # 近似重复画面必须整体同组，否则验证分数会泄漏到训练。
            for left in range(len(perceptual_groups)):
                left_hash, left_index = perceptual_groups[left]
                for right in range(left + 1, len(perceptual_groups)):
                    right_hash, right_index = perceptual_groups[right]
                    if (left_hash ^ right_hash).bit_count() <= near_dup_threshold:
                        union(left_index, right_index)

            groups: dict[int, list[int]] = {}
            for index in range(len(all_rows)):
                groups.setdefault(find(index), []).append(index)
            val_idx = _select_validation_groups(
                all_rows, groups, self.labels,
                val_ratio=val_ratio, seed=seed,
            )
        for i, (p, idxs, _primary) in enumerate(all_rows):
            if use_export_split:
                continue
            is_val = i in val_idx
            if (split == "val") != is_val:
                continue
            self.items.append((p, idxs))
        if use_export_split:
            for root, rows in sources:
                for row in rows:
                    fn = row.get("filename") or ""
                    if (row.get("split") or "").strip().lower() != split:
                        continue
                    p = root / "images" / fn
                    if not p.exists():
                        continue
                    raw = row.get("labels") or row.get("screen_id") or ""
                    names = [x.strip() for x in str(raw).replace("|", ";").split(";") if x.strip()]
                    idxs = sorted({self.label_index[n] for n in names if n in self.label_index})
                    if idxs:
                        self.items.append((p, idxs))

    def __len__(self) -> int:
        return len(self.items)

    def _load(self, path: Path) -> np.ndarray | None:
        img = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
        return img

    def _augment(self, img: np.ndarray) -> np.ndarray:
        a = self.aug
        rng = self.nprng
        out = img
        if a.brightness > 0:
            out = np.clip(out.astype(np.float32) + rng.uniform(-a.brightness, a.brightness) * 255, 0, 255)
        if a.contrast > 0:
            f = 1.0 + rng.uniform(-a.contrast, a.contrast)
            out = np.clip((out.astype(np.float32) - 127.5) * f + 127.5, 0, 255)
        out = out.astype(np.uint8)
        if a.gamma_range[0] != 1.0:
            g = rng.uniform(*a.gamma_range)
            if abs(g - 1.0) > 0.02:
                lut = np.clip(((np.arange(256) / 255.0) ** g) * 255, 0, 255).astype(np.uint8)
                out = cv2.LUT(out, lut)
        if a.hue_shift > 0:
            hsv = cv2.cvtColor(out, cv2.COLOR_BGR2HSV).astype(np.int16)
            hsv[..., 0] = (hsv[..., 0] + rng.randint(-int(a.hue_shift), int(a.hue_shift))) % 180
            out = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)
        if a.noise_sigma > 0:
            noise = rng.normal(0, a.noise_sigma, out.shape).astype(np.float32)
            out = np.clip(out.astype(np.float32) + noise, 0, 255).astype(np.uint8)
        if a.blur_prob and rng.random() < a.blur_prob:
            k = rng.choice([3, 5])
            out = cv2.GaussianBlur(out, (k, k), 0)
        if a.jpeg_prob and rng.random() < a.jpeg_prob:
            q = rng.randint(*a.jpeg_range)
            ok, buf = cv2.imencode(".jpg", out, [int(cv2.IMWRITE_JPEG_QUALITY), q])
            if ok:
                out = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        if a.scale_range[0] != 1.0 or a.scale_range[1] != 1.0:
            s = rng.uniform(*a.scale_range)
            if abs(s - 1.0) > 0.005:
                H, W = out.shape[:2]
                nh, nw = int(H * s), int(W * s)
                resized = cv2.resize(out, (nw, nh), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
                if s >= 1.0:
                    y0 = rng.randint(0, max(1, nh - H))
                    x0 = rng.randint(0, max(1, nw - W))
                    out = resized[y0 : y0 + H, x0 : x0 + W]
                else:
                    pad_y, pad_x = (H - nh) // 2, (W - nw) // 2
                    canvas = np.zeros((H, W, 3), np.uint8)
                    canvas[pad_y : pad_y + nh, pad_x : pad_x + nw] = resized
                    out = canvas
        if a.shift_px > 0:
            dx, dy = rng.randint(-a.shift_px, a.shift_px), rng.randint(-a.shift_px, a.shift_px)
            if dx or dy:
                M = np.float32([[1, 0, dx], [0, 1, dy]])
                out = cv2.warpAffine(out, M, (out.shape[1], out.shape[0]), borderMode=cv2.BORDER_REPLICATE)
        if a.occlude_prob and rng.random() < a.occlude_prob:
            H, W = out.shape[:2]
            ow, oh = rng.randint(W // 8, W // 3), rng.randint(H // 8, H // 3)
            ox, oy = rng.randint(0, W - ow), rng.randint(0, H - oh)
            color = tuple(int(c) for c in rng.randint(0, 255, 3))
            out = out.copy()
            cv2.rectangle(out, (ox, oy), (ox + ow, oy + oh), color, -1)
        return out

    def __getitem__(self, i: int) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        path, idxs = self.items[i]
        img = self._load(path)
        if img is None:  # 极少数损坏文件：返回全黑，target 保持不变
            img = np.zeros((INPUT_H * 4, INPUT_W * 4, 3), np.uint8)
        if self.split == "train":
            img = self._augment(img)
        img = cv2.resize(img, (self.w, self.h), interpolation=cv2.INTER_AREA)
        arr = img.astype(np.float32) / 255.0
        arr = (arr - np.array(IMAGENET_MEAN[::-1], np.float32)) / np.array(IMAGENET_STD[::-1], np.float32)
        tensor = torch.from_numpy(np.ascontiguousarray(arr.transpose(2, 0, 1)))
        target = torch.zeros(len(self.labels), dtype=torch.float32)
        target[torch.tensor(idxs, dtype=torch.long)] = 1.0
        # 第三个返回值必须是**定长**张量，否则 DataLoader 的 default_collate 会因
        # 多标签样本的变长 list 直接抛 "each element in list of batch should be of equal size"
        # （单标签数据集碰巧全是长度 1 才没暴露，合成数据含 271 张多标签帧后立刻炸）。
        idx_t = torch.full((len(self.labels),), -1, dtype=torch.long)
        for pos, ix in enumerate(idxs):
            idx_t[pos] = ix
        return tensor, target, idx_t

    # ------------------------------------------------------------------ #
    def label_counts(self) -> dict[str, int]:
        c = {label: 0 for label in self.labels}
        for _, idxs in self.items:
            for i in idxs:
                c[self.labels[i]] += 1
        return c

    def pos_weight(self) -> torch.Tensor:
        mat = np.zeros((len(self), len(self.labels)), np.float64)
        for r, (_, idxs) in enumerate(self.items):
            mat[r, idxs] = 1.0
        pos = mat.sum(axis=0)
        neg = mat.shape[0] - pos
        w = np.clip((neg + 1e-6) / (pos + 1e-6), 1.0, 30.0)
        return torch.tensor(w, dtype=torch.float32)


def build_stats(roots: Sequence[str | Path], labels: Sequence[str]) -> DatasetStats:
    tr = UiDataset(roots, labels, split="train")
    va = UiDataset(roots, labels, split="val")
    st = DatasetStats(
        total=len(tr) + len(va),
        train=len(tr),
        val=len(va),
        num_labels=len(labels),
        labels=list(labels),
        per_label=tr.label_counts(),
        per_label_val=va.label_counts(),
        source_dirs=[str(Path(r)) for r in roots],
    )
    st.multi_label_frames = sum(1 for _, idx in tr.items if len(idx) > 1)
    return st


def discover_labels(roots: Sequence[str | Path]) -> list[str]:
    """从数据源里发现全部标签，按字母序固定顺序（保证多次训练 label index 一致）。"""
    found: set[str] = set()
    for root, rows in collect_sources(roots):
        for row in rows:
            raw = row.get("labels") or row.get("label") or row.get("screen_id") or ""
            for n in str(raw).replace("|", ";").split(";"):
                n = n.strip()
                if n:
                    found.add(n)
    return sorted(found)
